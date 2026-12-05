import argparse
import glob
import json
import subprocess
import sys
from pathlib import Path


def load_jsonl(path: Path):
    items = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def format_example(example, tokenizer):
    messages = example.get("messages") or []
    text = tokenizer.apply_chat_template(
        messages,
        tokenize=False,
        add_generation_prompt=False,
    )
    return {"text": text}


def move_obj(obj, device):
    import torch

    if isinstance(obj, torch.Tensor):
        return obj.to(device, non_blocking=True) if obj.device != device else obj
    if isinstance(obj, tuple):
        return tuple(move_obj(x, device) for x in obj)
    if isinstance(obj, list):
        return [move_obj(x, device) for x in obj]
    if isinstance(obj, dict):
        return {k: move_obj(v, device) for k, v in obj.items()}
    return obj


def make_pre_hook(device):
    def hook(_module, args, kwargs):
        return move_obj(args, device), move_obj(kwargs, device)

    return hook


def make_post_hook(device):
    def hook(_module, _args, output):
        return move_obj(output, device)

    return hook


def resolve_local_snapshot(base_model: str) -> str:
    if Path(base_model).exists():
        return base_model
    repo_dir = base_model.replace("/", "--")
    matches = sorted(
        glob.glob(f"{Path.home()}/.cache/huggingface/hub/models--{repo_dir}/snapshots/*")
    )
    return matches[-1] if matches else base_model


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-model", default="synthetic0x/Qwen4-35B-A3B-Heretic")
    parser.add_argument("--train-file", default="data/safi_lora_v1/sft_train.jsonl")
    parser.add_argument("--val-file", default="data/safi_lora_v1/sft_val.jsonl")
    parser.add_argument("--out-dir", default="out/safi-qwen4-35b-a3b-lora")
    parser.add_argument("--max-seq-length", type=int, default=2048)
    parser.add_argument("--lora-r", type=int, default=16)
    parser.add_argument("--lora-alpha", type=int, default=32)
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--lr", type=float, default=1e-4)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--grad-accum", type=int, default=16)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--llama-cpp-dir", default="")
    parser.add_argument("--gguf-outtype", default="f16", choices=["f16", "bf16", "q8_0"])
    args = parser.parse_args()

    import torch
    from datasets import Dataset
    from peft import LoraConfig, get_peft_model
    from transformers import AutoConfig, AutoModelForCausalLM, AutoTokenizer
    from trl import SFTConfig, SFTTrainer

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    peft_dir = out_dir / "lora_peft"

    cfg = AutoConfig.from_pretrained(args.base_model, trust_remote_code=True)
    text_cfg = getattr(cfg, "text_config", cfg)
    num_layers = int(getattr(text_cfg, "num_hidden_layers", 40))

    tokenizer = AutoTokenizer.from_pretrained(args.base_model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        args.base_model,
        device_map=None,
        dtype=torch.bfloat16,
        low_cpu_mem_usage=True,
        trust_remote_code=True,
    )
    model.config.use_cache = False

    lora_layers = list(range(2, num_layers))
    peft_config = LoraConfig(
        r=args.lora_r,
        lora_alpha=args.lora_alpha,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        layers_to_transform=lora_layers,
        layers_pattern="layers",
        target_modules=[
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ],
    )
    model = get_peft_model(model, peft_config)
    model.print_trainable_parameters()

    cuda0 = torch.device("cuda:0")
    cpu = torch.device("cpu")
    base_causal = model.base_model.model
    inner = base_causal.model

    for attr in ("embed_tokens", "rotary_emb", "norm", "hyper_connection_mixer"):
        if hasattr(inner, attr) and getattr(inner, attr) is not None:
            getattr(inner, attr).to(cuda0)

    for i, layer in enumerate(inner.layers):
        if hasattr(layer, "ple") and layer.ple is not None:
            for name, child in layer.named_children():
                if name != "ple":
                    child.to(cuda0)
            for pname, pchild in layer.ple.named_children():
                if pname != "ple_embedding":
                    pchild.to(cuda0)
            layer.ple.ple_embedding.register_forward_pre_hook(make_pre_hook(cpu), with_kwargs=True)
            layer.ple.ple_embedding.register_forward_hook(make_post_hook(cuda0))
        else:
            layer.to(cuda0)

    base_causal.lm_head.to(cuda0)
    model.hf_device_map = {"model.layers.1.ple.ple_embedding": "cpu", "lm_head": 0}

    train_raw = load_jsonl(Path(args.train_file))
    val_raw = load_jsonl(Path(args.val_file))

    train_ds = Dataset.from_list([format_example(x, tokenizer) for x in train_raw])
    val_ds = Dataset.from_list([format_example(x, tokenizer) for x in val_raw])

    sft_cfg = SFTConfig(
        output_dir=str(out_dir / "checkpoints"),
        dataset_text_field="text",
        max_length=args.max_seq_length,
        per_device_train_batch_size=args.batch_size,
        per_device_eval_batch_size=args.batch_size,
        gradient_accumulation_steps=args.grad_accum,
        num_train_epochs=args.epochs,
        learning_rate=args.lr,
        warmup_steps=5,
        lr_scheduler_type="cosine",
        weight_decay=0.01,
        optim="adamw_torch",
        bf16=True,
        logging_steps=5,
        eval_strategy="epoch",
        save_strategy="epoch",
        save_total_limit=1,
        seed=args.seed,
        packing=False,
        report_to="none",
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
    )

    trainer = SFTTrainer(
        model=model,
        processing_class=tokenizer,
        train_dataset=train_ds,
        eval_dataset=val_ds,
        args=sft_cfg,
    )

    trainer.train()

    peft_dir.mkdir(parents=True, exist_ok=True)
    trainer.model.save_pretrained(str(peft_dir))
    tokenizer.save_pretrained(str(peft_dir))
    print(f"Saved PEFT LoRA adapter to: {peft_dir}", flush=True)

    if args.llama_cpp_dir:
        converter = Path(args.llama_cpp_dir) / "convert_lora_to_gguf.py"
        if not converter.exists():
            raise FileNotFoundError(f"Converter not found: {converter}")
        gguf_out = out_dir / "safi-qwen4-35b-a3b-lora.gguf"
        cmd = [
            sys.executable,
            str(converter),
            "--base",
            resolve_local_snapshot(args.base_model),
            "--outfile",
            str(gguf_out),
            "--outtype",
            args.gguf_outtype,
            str(peft_dir),
        ]
        subprocess.run(cmd, check=True)
        print(f"Converted GGUF LoRA to: {gguf_out}", flush=True)


if __name__ == "__main__":
    main()
