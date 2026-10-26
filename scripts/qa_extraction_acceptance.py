"""Full native extraction acceptance using a generated, independent test map."""
import argparse
import json
import os
from pathlib import Path
import sys

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output-dir',type=Path,required=True)
parser.add_argument('--backend',choices=('windows','offscreen'),default='windows')
args=parser.parse_args()
args.output_dir.mkdir(parents=True,exist_ok=False)
os.environ['QT_QPA_PLATFORM']=args.backend
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'tests')]
from test_extraction_ui import ExtractionUITests
ExtractionUITests.setUpClass()
case=ExtractionUITests()
case.setUp()
try:
    report=case.exercise_complete_workflow(args.output_dir.resolve())
    report['backend']=args.backend
    report['fixture']='Independent synthetic acceptance raster; not authentic historical borders'
    (args.output_dir/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False),flush=True)
finally:
    case.tearDown()
