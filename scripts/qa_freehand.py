"""Native Windows synthetic GUI acceptance. No personal inputs or source writes."""
import os,sys,json,hashlib
from pathlib import Path
from time import perf_counter
os.environ['QT_QPA_PLATFORM']='windows'
root=Path(__file__).resolve().parents[1];sys.path[:0]=[str(root),str(root/'tests')]
from test_freehand_ui import FreehandUI
from worldforge.loader import DATA_PATH,ADM1_PATH
out=root/'outputs'/'freehand-native';out.mkdir(exist_ok=False)
hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (DATA_PATH,ADM1_PATH)}
t=FreehandUI('test_escape_no_formal_changes');t.setUpClass();t.setUp()
try:
    start=perf_counter();t.draw();elapsed=(perf_counter()-start)*1000
    assert t.d.plan is not None,t.d.info.text()
    t.w.grab().save(str(out/'preview.png'));t.d.grab().save(str(out/'controls.png'))
    plan=t.d.plan;start=perf_counter();t.d.commit();commit_ms=(perf_counter()-start)*1000
    assert t.w.editor.project.custom_features==plan.after
    t.w._apply_edit(t.w.editor.undo());assert t.w.editor.project.custom_features==plan.before
    t.w._apply_edit(t.w.editor.redo());assert t.w.editor.project.custom_features==plan.after
    assert t.w.save_project(out/'freehand-project.json');assert t.w.open_project(out/'freehand-project.json')
    assert t.w.editor.project.custom_features==plan.after
    t.v.export_png(out/'map.png',1200);t.w.grab().save(str(out/'confirmed.png'))
    assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in hashes.items())
    report={'backend':'windows','fixture':'synthetic adjacent squares, no historical accuracy claim',
        'parents':len(plan.children),'children':sum(map(len,plan.children.values())),
        'stroke_plus_preview_ms':elapsed,'confirm_ms':commit_ms,'undo_redo_save_reopen':True,'source_hashes_unchanged':True}
    (out/'result.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report))
finally:t.tearDown()
