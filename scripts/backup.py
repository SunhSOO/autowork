import sqlite3
import argparse
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description='Create a transaction-safe SQLite backup')
parser.add_argument('destination',type=Path,help='Folder on separate storage')
args=parser.parse_args()
source=ROOT/'data/weeknote.sqlite3'
if not source.exists(): raise SystemExit('No database exists yet.')
args.destination.mkdir(parents=True,exist_ok=True)
target=args.destination/('weeknote-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'.sqlite3')
with sqlite3.connect(source) as src,sqlite3.connect(target) as dst: src.backup(dst)
print(str(target))
