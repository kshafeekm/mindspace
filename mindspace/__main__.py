"""Run Mindspace: python -m mindspace   (add --demo for a scripted demo: no model, no permissions)"""

import argparse

args = argparse.ArgumentParser(prog="python -m mindspace", description=__doc__)
args.add_argument("--demo", action="store_true", help="play a scripted task in the real interface; nothing on this computer is touched")
if args.parse_args().demo:
    from .demo import prepare
    prepare()          # before anything reads the settings: the demo has its own data folder and port

from .main import main  # noqa: E402

main()
