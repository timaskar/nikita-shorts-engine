"""Build the 8-minute documentary from its local picture, audio and timing files."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from documentary import main

if __name__=="__main__":
    main(HERE)
