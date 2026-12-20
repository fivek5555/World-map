"""The editor owns cancellation, temporary files and the only publication step."""
import json
import os
from pathlib import Path
from .runtime import documents
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer, Qt
from PySide6.QtWidgets import (QDialog, QFileDialog, QLabel, QMessageBox,
                               QProgressBar, QPushButton, QVBoxLayout)
from .storage import encode_project
from .loader import ADM1_SHA256
from .atlas import page_plan, entries
from .print_engine import dimensions, estimate
from .work_settings import capture, freeze, print_camera

from .runtime import ROOT,CACHE,FROZEN


def worker_arguments(folder,destination):
    if FROZEN:
        return ['--export-worker',str(folder),str(destination),str(os.getpid())]
    return ['-B','-m','worldforge.export_worker','--watch-parent',str(folder),str(destination)]


def version(path):
    try:
        stat = path.stat()
        return (stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns)
    except FileNotFoundError:
        return None


def publish(temp,target,previous):
    if version(target)!=previous:
        raise ValueError('导出期间目标文件已变化，已保留该文件，请另存为')
    with temp.open('rb') as f:
        f.seek(-12,2)
        if f.read()!=bytes.fromhex('0000000049454e44ae426082'):
            raise ValueError('PNG 未完整写入')
    if previous:
        os.replace(temp,target)
    else:
        # On Windows rename never replaces a concurrently created file.
        if os.name=='nt':
            os.rename(temp,target)
        else:
            os.link(temp,target)


def snapshot(host,source,edge,spec,size,scope="viewport"):
    v = host.map_view
    context = v.context
    level,zoom = print_camera(v,source,("world" if spec.scope=="world" else "custom") if spec else scope)
    job = dict(display=capture(host),rect=source.getRect(),edge=edge,size=size,
               layout=freeze(spec,source) if spec else None,level=level,
               lod=v.lod.enabled,zoom=zoom,regions=v.region_mode,
               adm0=v.layers['ADM0'].visible,adm1=v.layers['ADM1'].visible,
               custom=context.custom_active,visibility=dict(context.visibility),context={})
    sources = {'snapshot':(host.editor.project,v.layers['ADM1'].features.values())}
    for key,features in context.sources.items():
        if not context.visibility.get(key) or (key=='modern')!=context.custom_active:
            continue
        workspace = next((ws for ws in host.geographies.values() if ws.features is features),None)
        if workspace is None:
            raise ValueError('请重新选择参照地图')
        sources[key] = (workspace.editor.project,features)
    return job,sources


def write_inputs(folder,job,sources):
    # The application-modal dialog holds the editor read-only until this finishes.
    for key,(project,features) in sources.items():
        (folder/(key+'.json')).write_bytes(encode_project(project))
        extra = None
        if project.custom_features is None and project.dataset.sha256!=ADM1_SHA256:
            extra = [vars(f) for f in features]
        if key=='snapshot':
            job['features'] = extra
        else:
            job['context'][key] = extra
    with (folder/'job.json').open('w',encoding='utf8') as f:
        json.dump(job,f,ensure_ascii=False,allow_nan=False)


class Progress(QDialog):
    def __init__(self,parent,size):
        super().__init__(parent)
        self.setWindowTitle('导出 PNG')
        self.setMinimumWidth(425)
        self.setWindowModality(Qt.ApplicationModal)
        form = QVBoxLayout(self)
        form.addWidget(QLabel(estimate(size)))
        self.stage = QLabel('准备地图数据及标注布局…')
        form.addWidget(self.stage)
        self.bar = QProgressBar()
        form.addWidget(self.bar)
        cancel = QPushButton('取消导出')
        cancel.clicked.connect(self.reject)
        form.addWidget(cancel)
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(ROOT))
        env = QProcessEnvironment.systemEnvironment()
        env.insert('PYTHONUTF8','1')
        self.process.setProcessEnvironment(env)
        self.process.readyReadStandardOutput.connect(self.read)
        self.process.finished.connect(self.finished_job)
        self.process.errorOccurred.connect(self.error)
        self.failure = ''
        self.complete = False
        self.cancelled = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.start_worker)

    def start_worker(self):
        if not self.future.done():
            return
        self.timer.stop()
        if self.cancelled:
            super().reject()
            return
        try:
            self.future.result()
        except Exception as exc:
            self.failure = str(exc) or '无法准备导出数据'
            super().reject()
            return
        if FROZEN:
            self.offset = 0
            self.monitor = QTimer(self)
            self.monitor.timeout.connect(self.read)
            self.monitor.start(100)
        self.process.start(sys.executable,worker_arguments(self.folder,self.destination))

    def read(self):
        if FROZEN:
            try:
                with (self.folder/'progress.jsonl').open('rb') as f:
                    f.seek(self.offset)
                    for line in f:
                        if not line.endswith(b'\n'):
                            break
                        self.offset += len(line)
                        self.report(line)
            except OSError:
                pass
            return
        while self.process.canReadLine():
            self.report(bytes(self.process.readLine()))

    def report(self,line):
        try:
            stage,value,_ = json.loads(line)
        except (ValueError,TypeError):
            return
        if value<0:
            self.failure = stage
        else:
            self.stage.setText(stage)
            self.bar.setValue(value)
            self.complete = value==99

    def error(self,code):
        if code==QProcess.FailedToStart:
            self.failure = self.process.errorString()
            super().reject()

    def finished_job(self,code,status):
        if hasattr(self,"monitor"):
            self.monitor.stop()
        self.read()
        if not self.cancelled and status==QProcess.NormalExit and code==0 and self.complete:
            self.accept()
            return
        if not self.cancelled and not self.failure:
            self.failure = bytes(self.process.readAllStandardError()).decode('utf8','replace')[-480:] or '导出进程异常退出'
        super().reject()

    def stop_worker(self):
        if FROZEN:
            # onedir starts the interpreter directly, with no venv launcher.
            self.process.kill()
        else:
            self.process.closeWriteChannel()

    def reject(self):
        self.cancelled = True
        self.stage.setText('正在取消并清理临时文件…')
        if self.process.state()!=QProcess.NotRunning:
            self.stop_worker()
        elif not self.timer.isActive():
            super().reject()

    def run(self,inputs,folder,destination):
        self.destination = destination
        self.folder = folder
        with ThreadPoolExecutor(max_workers=1) as pool:
            self.future = pool.submit(write_inputs,folder,*inputs)
            self.timer.start(40)
            try:
                result = self.exec()
            finally:
                self.timer.stop()
                if self.process.state()!=QProcess.NotRunning:
                    self.stop_worker()
                    self.process.waitForFinished(-1)
        if self.failure and not self.cancelled:
            raise ValueError(self.failure)
        return result==QDialog.Accepted and self.complete and not self.cancelled


def export_png(host,source,edge,spec=None,parent=None,*,scope="viewport"):
    parent = parent or host
    if getattr(host,'_exporting',False):
        return False
    v = host.map_view
    try:
        if not host._is_map_ready() or v._painting:
            raise ValueError('请等待地图加载完成并结束笔划')
        size = page_plan(v,spec,source,entries(v,source)).size if spec else dimensions(source,edge)
        name = 'worldforge-atlas.png' if spec else 'worldforge-map.png'
        path,_ = QFileDialog.getSaveFileName(parent,'导出 PNG · '+estimate(size).splitlines()[0],
                    str(documents()/name),'PNG 图片 (*.png)',options=QFileDialog.DontConfirmOverwrite)
        if not path:
            return False
        target = Path(path)
        if not target.suffix:
            target = target.with_suffix('.png')
        if (target.suffix.lower()!='.png' or target.is_symlink() or
                target.resolve() in v.references.source_paths or target.resolve() in host._protected_paths):
            raise ValueError('请选择独立的 .png 路径，不能覆盖参考图或数据源')
        previous = version(target)
        if previous and QMessageBox.question(parent,'确认覆盖',f'{target.name} 已存在，是否覆盖？',
                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
            return False
        host._exporting = True
        progress = host._active_export = Progress(parent,size)
        try:
            inputs = snapshot(host,source,edge,spec,size,scope)
            # Only the PNG may enter a shared/synchronised output directory.
            cache = CACHE
            cache.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(prefix='.wf-export-',dir=target.parent) as directory:
                with tempfile.TemporaryDirectory(prefix='print-',dir=cache) as private:
                    if not progress.run(inputs,Path(private),Path(directory)):
                        return False
                publish(Path(directory)/'result.png',target,previous)
        finally:
            host._active_export = None
            host._exporting = False
            progress.deleteLater()
        host.statusBar().showMessage(f'已导出 {target.name} · {size[0]} × {size[1]}')
        return True
    except (OSError,ValueError,RuntimeError,MemoryError) as exc:
        QMessageBox.warning(parent,'PNG 导出失败',str(exc) or '请降低分辨率')
        return False
