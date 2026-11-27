"""coach CLI entry (L7): python -I coach.py doctor | probe | init | run --until HH:MM | lock | freeze |
bench variant [--world fake|live] [--check]. See README.md."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops the cwd from sys.path

from coach.loop.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
