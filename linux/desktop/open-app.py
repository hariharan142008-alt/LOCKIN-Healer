#!/usr/bin/python3
"""Open the notebook, or go directly to Healer with --support."""
import argparse
import os
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--support', action='store_true', help='open directly to Healer')
    args = parser.parse_args()
    companion = Path(__file__).resolve().with_name('lockin.py')
    action = '--open-support' if args.support else '--open-dashboard'
    os.execv(sys.executable, [sys.executable, str(companion), action])


if __name__ == '__main__':
    main()
