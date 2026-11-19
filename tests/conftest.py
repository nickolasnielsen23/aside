import os
import sys
from pathlib import Path

os.environ.pop("ASIDE_FAKE_LLM", None)  # must be unset before aside.llm is imported
os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test-not-real"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
