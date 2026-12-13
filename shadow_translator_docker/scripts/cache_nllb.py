from huggingface_hub import snapshot_download

snapshot_download(
    "facebook/nllb-200-distilled-600M",
    allow_patterns=["*.json", "*.model", "model.safetensors"],
)
