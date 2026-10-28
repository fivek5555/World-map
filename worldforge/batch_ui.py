"""Background batch extraction, explicit ROI and per-candidate human review."""
from dataclasses import replace
from math import floor,ceil
from threading import Event
from time import monotonic
import numpy as np
from PySide6.QtCore import QEvent,QPointF,QRectF,Qt,QThread,Signal
from PySide6.QtGui import QAction,QColor,QFont,QImage,QPen,QPolygonF
from PySide6.QtWidgets import (QDialog,QFormLayout,QHBoxLayout,QLabel,QPushButton,
    QSpinBox,QDoubleSpinBox,QTableWidget,QTableWidgetItem,QGraphicsPathItem,
    QGraphicsSimpleTextItem,QGraphicsPolygonItem,QMessageBox,QPlainTextEdit)
from .batch_extraction import BatchOptions,BatchCancelled,extract_batch
from .extraction_ui import effective_coefficients
from .reference_view import read_reference_image,reference_transform,reference_digest
from .political_view import geometry_path


class BatchWorker(QThread):
    progress=Signal(int,str)
    result=Signal(object)
    failed=Signal(str)
    cancelled_signal=Signal()

    def __init__(self,rgb,roi,coefficients,options,existing,parent):
        super().__init__(parent)
        self.rgb=rgb
        self.roi,self.coefficients,self.options,self.existing=roi,coefficients,options,existing
        self.cancelled=Event()

    def run(self):
        stamp=[0.]
        def progress(value,text):
            now=monotonic()
            if value in (1,100) or now-stamp[0]>.08:
                stamp[0]=now
                self.progress.emit(value,text)
        try:
            result=extract_batch(self.rgb,self.roi,self.coefficients,self.options,
                                 existing=self.existing,cancelled=self.cancelled.is_set,progress=progress)
            if self.cancelled.is_set(): raise BatchCancelled()
            self.result.emit(result)
        except BatchCancelled:
            self.cancelled_signal.emit()
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.rgb=None
            self.existing=()


class BatchDialog(QDialog):
    def __init__(self,window,layer):
        super().__init__(window)
        self.window,self.editor,self.layer=window,window.editor,layer
        self.coefficients=effective_coefficients(layer)
        self._source_features=self.editor.project.custom_features
        self.worker=None
        self.result=None
        self.previews=[]
        self.roi_item=None
        self._press=None
        self._committing=False
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle('批量提取历史地块 · 所有候选须逐项人工审核')
        self.resize(860,700)
        self.image,digest=read_reference_image(layer.image_path)
        if digest!=layer.image_sha256 or (self.image.width(),self.image.height())!=(layer.width,layer.height):
            raise ValueError('图片内容/尺寸已改变；请先重新定位')
        if min(layer.width,layer.height)<8: raise ValueError('图片太小，批量范围须至少8×8')
        self.rgb_image=self.image.convertToFormat(QImage.Format.Format_RGB888)
        rows=np.frombuffer(self.rgb_image.bits(),np.uint8).reshape(layer.height,self.rgb_image.bytesPerLine())
        self.rgb=rows[:,:layer.width*3].reshape(layer.height,layer.width,3)
        form=QFormLayout(self)
        note=QLabel('先在地图上框选识别范围（显示实际采用的图片像素矩形），或修改像素范围。\n'
                    '同色不相连地区保持独立；同色相邻、图例、文字、海洋需人工核验。所有候选默认不勾选。')
        note.setWordWrap(True); form.addRow(note)
        self.roi_button=QPushButton('在地图框选识别范围'); self.roi_button.setCheckable(True)
        form.addRow(self.roi_button)
        row=QHBoxLayout(); self.roi_fields=[]
        for label,value,maximum in (('X',0,layer.width-8),('Y',0,layer.height-8),('宽',layer.width,layer.width),('高',layer.height,layer.height)):
            field=QSpinBox(); field.setRange(0 if label in ('X','Y') else 8,max(8,maximum)); field.setValue(value)
            field.valueChanged.connect(self.invalidate)
            row.addWidget(QLabel(label));row.addWidget(field);self.roi_fields.append(field)
        form.addRow(row)
        self.tolerance=QSpinBox();self.tolerance.setRange(2,80);self.tolerance.setValue(20)
        self.min_area=QSpinBox();self.min_area.setRange(9,4_000_000);self.min_area.setValue(300)
        self.edges=QSpinBox();self.edges.setRange(0,240);self.edges.setValue(60)
        self.closing=QSpinBox();self.closing.setRange(0,3);self.closing.setValue(1)
        self.holes=QSpinBox();self.holes.setRange(0,20000);self.holes.setValue(64)
        self.simplify=QDoubleSpinBox();self.simplify.setRange(0,5);self.simplify.setSingleStep(.25);self.simplify.setValue(.75)
        self.parameters=(self.tolerance,self.min_area,self.edges,self.closing,self.holes,self.simplify,*self.roi_fields)
        for label,field in [('颜色量化容差（编码Lab）',self.tolerance),('最小区域面积（像素²）',self.min_area),
                            ('边界检测阈值（0关闭）',self.edges),('边界缝隙闭合半径',self.closing),
                            ('文字小孔填补面积',self.holes),('轮廓简化（像素）',self.simplify)]:
            field.valueChanged.connect(self.invalidate);form.addRow(label,field)
        buttons=QHBoxLayout()
        self.run_button=QPushButton('后台批量识别 / 重新预览');self.run_button.clicked.connect(self.start)
        self.cancel_button=QPushButton('取消当前任务');self.cancel_button.clicked.connect(self.cancel_task);self.cancel_button.setEnabled(False)
        buttons.addWidget(self.run_button);buttons.addWidget(self.cancel_button);form.addRow(buttons)
        self.status=QLabel('尚未识别；最多400万像素、128个候选。');self.status.setWordWrap(True);form.addRow(self.status)
        self.details=QPlainTextEdit();self.details.setReadOnly(True);self.details.setMaximumHeight(85)
        self.details.setPlaceholderText('背景、截断区域和失败详情；候选自身警告见表格。');form.addRow(self.details)
        self.table=QTableWidget(0,5);self.table.setHorizontalHeaderLabels(['保留','编号','新地块名称','像素面积','质量 / 警告'])
        self.table.setColumnWidth(0,45);self.table.setColumnWidth(1,45);self.table.setColumnWidth(2,160);self.table.setColumnWidth(3,80);self.table.setColumnWidth(4,390)
        self.table.itemChanged.connect(self.review_changed)
        form.addRow(self.table)
        self.confirm=QPushButton('确认勾选候选：一次创建 / 一次撤销');self.confirm.setEnabled(False);self.confirm.clicked.connect(self.commit)
        form.addRow(self.confirm)
        close=QPushButton('关闭（取消未完成任务，不创建地块）');close.clicked.connect(self.reject);form.addRow(close)
        self.window.map_view.viewport().installEventFilter(self)
        self.roi_button.toggled.connect(lambda checked:self.window._update_historical_selection_info())
        self.draw_roi()

    def roi(self):
        x,y,w,h=(f.value() for f in self.roi_fields)
        w=min(w,self.layer.width-x);h=min(h,self.layer.height-y)
        if min(w,h)<8 or w*h>4_000_000: raise ValueError('框选范围须至少8×8且不超过400万像素')
        return x,y,w,h

    def options(self):
        return BatchOptions(self.tolerance.value(),self.min_area.value(),self.edges.value(),self.closing.value(),self.holes.value(),self.simplify.value())

    def draw_roi(self):
        if self.roi_item is not None:
            self.window.map_view.scene().removeItem(self.roi_item);self.roi_item=None
        try: x,y,w,h=self.roi()
        except ValueError: return
        polygon=QPolygonF([QPointF(x,y),QPointF(x+w,y),QPointF(x+w,y+h),QPointF(x,y+h)])
        item=QGraphicsPolygonItem(reference_transform(self.layer).map(polygon))
        pen=QPen(QColor('#663c91'),1.5,Qt.PenStyle.DashLine);pen.setCosmetic(True)
        item.setPen(pen);item.setZValue(36);item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.window.map_view.scene().addItem(item);self.roi_item=item

    def clear_preview(self):
        for item,_ in self.previews:
            self.window.map_view.scene().removeItem(item)
        self.previews=[]

    def invalidate(self,*args):
        if self.worker: self.cancel_task()
        self.clear_preview();self.result=None;self.table.setRowCount(0);self.confirm.setEnabled(False)
        self.status.setText('参数或范围改变，请重新识别。');self.details.clear()
        self.draw_roi()

    def valid_reference(self):
        current=next((r for r in self.window.editor.project.reference_layers if r.layer_id==self.layer.layer_id),None)
        return (self.window.editor is self.editor and self.editor.project.custom_features is self._source_features and current is not None and current.transform is not None
                and current.year==self.layer.year and current.image_sha256==self.layer.image_sha256
                and (current.width,current.height)==(self.layer.width,self.layer.height)
                and effective_coefficients(current)==self.coefficients)

    def start(self):
        if self.worker: return
        try:
            if not self.valid_reference(): raise ValueError('工作区或配准已变化，请重新打开批量提取')
            if reference_digest(self.layer.image_path)!=self.layer.image_sha256: raise ValueError('原图内容改变，请重新定位')
            roi=self.roi();options=self.options();options.validate()
            self.invalidate()
            x,y,w,h=roi
            # Only the bounded ROI is copied for the worker; no QImage/QPixmap is passed.
            rgb=np.array(self.rgb[y:y+h,x:x+w],dtype=np.uint8,copy=True,order='C');rgb.setflags(write=False)
            existing=tuple(self.editor.project.custom_features or ()) if self.editor.project.custom_features is not None and self.editor.project.dataset.year==self.layer.year else ()
            worker=BatchWorker(rgb,roi,self.coefficients,options,existing,self.window)
            self.worker=worker;self.window._batch_workers.add(worker)
            worker.progress.connect(self.progress)
            worker.result.connect(self.received)
            worker.failed.connect(self.failed)
            worker.cancelled_signal.connect(self.cancelled)
            worker.finished.connect(self._task_finished)
            worker.finished.connect(self.window._batch_worker_finished)
            self.roi_button.setChecked(False);self.run_button.setEnabled(False);self.cancel_button.setEnabled(True)
            for field in self.parameters: field.setEnabled(False)
            self.roi_button.setEnabled(False)
            self.status.setText('后台识别运行中；可缩放、平移或取消，尚未创建任何地块。')
            worker.start()
        except (ValueError,OSError) as exc: self.status.setText('未开始：'+str(exc))

    def progress(self,value,text):
        if self.worker and not self.worker.cancelled.is_set(): self.status.setText(f'{value}% · {text}')

    def cancel_task(self):
        if self.worker:
            self.worker.cancelled.set();self.confirm.setEnabled(False);self.status.setText('正在取消；等待当前图像运算安全结束…')

    def cancelled(self):
        self.result=None;self.clear_preview();self.status.setText('已取消；未创建任何正式地块。')

    def failed(self,text):
        self.result=None;self.clear_preview();self.status.setText('识别失败，未创建地块：'+text)

    def _task_finished(self):
        was_cancelled=self.worker and self.worker.cancelled.is_set()
        self.worker=None
        if was_cancelled: self.cancelled()
        self.run_button.setEnabled(True);self.cancel_button.setEnabled(False);self.roi_button.setEnabled(True)
        for field in self.parameters: field.setEnabled(True)
        self.review_changed()

    def received(self,result):
        if not self.worker or self.worker.cancelled.is_set() or not self.valid_reference(): return
        self.result=result
        self.details.setPlainText('\n'.join(result.issues) or '未发现自动校验错误；这不证明行政边界正确，仍须逐项人工审核。')
        self.table.blockSignals(True);self.table.setRowCount(len(result.candidates))
        for row,candidate in enumerate(result.candidates):
            check=QTableWidgetItem();check.setFlags(Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsSelectable|(Qt.ItemFlag.NoItemFlags if candidate.blocked else Qt.ItemFlag.ItemIsUserCheckable))
            check.setCheckState(Qt.CheckState.Unchecked);self.table.setItem(row,0,check)
            for col,text in ((1,str(candidate.number)),(2,f'历史候选{candidate.number}'),(3,str(candidate.extraction.pixel_count)),
                             (4,('禁止创建；' if candidate.blocked else '待人工审核；')+'；'.join(candidate.warnings))):
                item=QTableWidgetItem(text)
                if col!=2: item.setFlags(Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsSelectable)
                item.setToolTip(text);self.table.setItem(row,col,item)
            path=QGraphicsPathItem(geometry_path(candidate.extraction.geography));path.setZValue(37);path.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            anchor=candidate.extraction.geography.representative_point()
            label=QGraphicsSimpleTextItem(str(candidate.number));label.setPos(anchor.x,-anchor.y);label.setFont(QFont('Microsoft YaHei UI',10));label.setBrush(QColor('#281c45'))
            label.setFlag(label.GraphicsItemFlag.ItemIgnoresTransformations,True);label.setZValue(38);label.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            self.window.map_view.scene().addItem(path);self.window.map_view.scene().addItem(label)
            self.previews.extend(((path,row),(label,row)))
        self.table.blockSignals(False)
        self.review_changed()

    def review_changed(self,*args):
        if not self.result: return
        accepted=sum(self.table.item(row,0).checkState()==Qt.CheckState.Checked and not c.blocked for row,c in enumerate(self.result.candidates))
        for item,row in self.previews:
            if not isinstance(item,QGraphicsPathItem): continue
            candidate=self.result.candidates[row]
            selected=self.table.item(row,0).checkState()==Qt.CheckState.Checked
            color=QColor('#bb3344' if candidate.blocked else '#198552' if selected else '#3160a0')
            pen=QPen(color,2 if selected else 1.3);pen.setCosmetic(True);item.setPen(pen)
            color.setAlpha(50 if selected else 15);item.setBrush(color)
        result=self.result
        self.status.setText(f'候选 {len(result.candidates)}；勾选 {accepted}；冲突 {sum(c.blocked for c in result.candidates)}；'
                            f'耗时 {result.elapsed:.2f}s；问题 {len(result.issues)}'+('；结果不完整' if result.incomplete else '')+'。所有候选均需人工核验。')
        self.status.setToolTip('\n'.join(result.issues))
        self.confirm.setEnabled(accepted>0 and self.worker is None)

    def commit(self):
        if not self.result or self.worker: return
        entries=[]
        for row,candidate in enumerate(self.result.candidates):
            if self.table.item(row,0).checkState()==Qt.CheckState.Checked:
                if candidate.blocked: self.status.setText('冲突候选禁止创建');return
                entries.append((candidate.extraction,[candidate.seed],self.options(),self.table.item(row,2).text()))
        if not entries: return
        try:
            if not self.valid_reference(): raise ValueError('工作区或配准已改变，请重新识别')
            current=next(r for r in self.editor.project.reference_layers if r.layer_id==self.layer.layer_id)
            self._committing=True
            ids=self.window.commit_extractions(entries,current,self.coefficients,batch_roi=self.result.roi)
            self.window.map_view.set_selection(ids)
            self.accept()
        except (ValueError,OSError) as exc:
            self._committing=False;self.status.setText('未创建任何地块：'+str(exc))

    def eventFilter(self,watched,event):
        if not self.isVisible() or not self.roi_button.isChecked() or self.window.map_view._space_down: return False
        kind=event.type()
        if kind==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:
            self._press=event.position().toPoint();return True
        if kind==QEvent.Type.MouseMove and self._press is not None: return True
        if kind==QEvent.Type.MouseButtonRelease and event.button()==Qt.MouseButton.LeftButton and self._press is not None:
            start,self._press=self._press,None
            view=self.window.map_view
            rect=QRectF(view.mapToScene(start),view.mapToScene(event.position().toPoint())).normalized()
            inverse,ok=reference_transform(self.layer).inverted()
            if ok:
                pixel=inverse.map(QPolygonF([rect.topLeft(),rect.topRight(),rect.bottomRight(),rect.bottomLeft()])).boundingRect()
                left=max(0,min(self.layer.width-8,floor(pixel.left())));top=max(0,min(self.layer.height-8,floor(pixel.top())))
                right=min(self.layer.width,max(left+8,ceil(pixel.right())));bottom=min(self.layer.height,max(top+8,ceil(pixel.bottom())))
                for field,value in zip(self.roi_fields,(left,top,right-left,bottom-top)): field.blockSignals(True);field.setValue(value);field.blockSignals(False)
                self.invalidate()
            self.roi_button.setChecked(False);return True
        return False

    def done(self,result):
        self.cancel_task();self.clear_preview()
        if self.roi_item is not None: self.window.map_view.scene().removeItem(self.roi_item);self.roi_item=None
        self.window.map_view.viewport().removeEventFilter(self)
        if self.window.batch_dialog is self: self.window.batch_dialog=None
        self.window._update_historical_selection_info()
        super().done(result)


class BatchMixin:
    def _setup_batch(self):
        self.batch_dialog=None;self._batch_workers=set()
        menu=self.menuBar().addMenu('批量历史提取')
        action=QAction('批量提取历史地块…',self);action.triggered.connect(self.open_batch_dialog);menu.addAction(action)

    def open_extraction_dialog(self):
        if getattr(self,'_batch_workers',None):
            QMessageBox.warning(self,'任务仍在运行','请先取消并等待批量任务结束');return None
        if getattr(self,'batch_dialog',None): self.batch_dialog.close()
        return super().open_extraction_dialog()

    def open_batch_dialog(self):
        try:
            if self._batch_workers: raise ValueError('请等待上一项任务取消/结束')
            if not self._is_editor_ready(): raise ValueError('请先切换到可编辑工作区并等待地图就绪')
            layer=self.selected_reference()
            if not layer or layer.transform is None or not layer.visible: raise ValueError('请选择并显示一张已配准参考图片')
            if self.reference_dialog and self.reference_dialog.isVisible(): raise ValueError('请先完成控制点配准')
            if self.extraction_dialog: self.extraction_dialog.close()
            if self.batch_dialog: self.batch_dialog.close()
            self.map_view.finish_stroke();self.reference_move.setChecked(False)
            self.batch_dialog=BatchDialog(self,layer);self.batch_dialog.show()
            self._update_historical_selection_info()
            return self.batch_dialog
        except (ValueError,OSError) as exc:
            QMessageBox.warning(self,'无法批量提取',str(exc));return None

    def _batch_worker_finished(self):
        worker=self.sender()
        self._batch_workers.discard(worker)
        worker.deleteLater()

    def _refresh_editor_ui(self):
        dialog=getattr(self,'batch_dialog',None)
        if dialog and not dialog._committing and not dialog.valid_reference(): dialog.close()
        super()._refresh_editor_ui()
