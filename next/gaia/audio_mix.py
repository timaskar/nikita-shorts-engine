"""Build the two Gaia episode audio versions from its mix plan."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from documentary_mix import main

if __name__ == '__main__':
    main(Path(__file__).resolve().parent)
