"""Compatibility entry point for the retired browser-based login."""
import sys
from generate_tokens import main

if __name__ == "__main__":
    if len(sys.argv) == 1:
        sys.argv.append("--local")
    main()
