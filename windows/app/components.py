from pathlib import Path
import os

def root():return Path(os.environ.get('MAILPILOT_ROOT',Path(__file__).resolve().parent))

def discover(settings):
    c=root()/'components'
    paths={'tesseract':c/'tesseract/tesseract.exe','tessdata':c/'tessdata','llama_cli':c/'llama/llama-completion.exe','model':c/'models/qwen2.5-1.5b-instruct-q4_k_m.gguf'}
    result=dict(settings)
    for key,path in paths.items():
        if not result.get(key) or not Path(result[key]).exists():result[key]=str(path) if path.exists() else ''
    return result
