"""Compare every case from benchmark_performance.py, including regressions."""
import argparse
import json
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('before', type=Path)
parser.add_argument('after', type=Path)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
before, after = [json.loads(path.read_text(encoding='utf-8')) for path in (args.before, args.after)]
for key in ('backend', 'python', 'pyside', 'events', 'adm1_sha256', 'viewport', 'feature_count', 'source_items'):
    if before[key] != after[key]: raise ValueError(f'Environment/data mismatch: {key}')


def value(mapping, path):
    for key in path.split('.'):
        mapping = mapping[key]
    return mapping


def change(old, new):
    percent = f'{(new / old - 1) * 100:+.1f}%' if old else '—'
    return f'{old:.3f} → {new:.3f} ({percent})'


lines = ['以下每格为“v0.8.3 → v0.8.4（相对变化）”；时间单位 ms，内存单位 MiB。',
         '负数表示耗时或占用下降；极小的缓存命中耗时百分比不具有统计意义。', '',
         f"冷启动：{change(before['cold_load_ms'], after['cold_load_ms'])}。", '']
groups = [
    [('滚轮处理', 'wheel.median_ms'), ('事件刷新', 'event_refresh.median_ms'),
     ('显式绘制', 'draw.median_ms'), ('平移刷新', 'pan_refresh.median_ms')],
    [('首次绘制', 'cold_draw_ms'), ('标签冷布局', 'cold_label_ms'), ('标签缓存命中', 'warm_label.median_ms')],
    [('PNG首次', 'png_cold_ms'), ('PNG稳定', 'png_warm.median_ms'),
     ('工作集MiB', 'memory.working_set_mb'), ('私有MiB', 'memory.private_mb')],
    [('滚轮P95', 'wheel.p95_ms'), ('刷新P95', 'event_refresh.p95_ms'),
     ('绘制P95', 'draw.p95_ms'), ('平移P95', 'pan_refresh.p95_ms')]]
casekey = lambda case: (case['display'], case['region'], case['extent'])
oldcases = {casekey(case): case for case in before['cases']}
if set(oldcases) != {casekey(case) for case in after['cases']}: raise ValueError('Case mismatch')
for columns in groups:
    lines += ['|地图 / 编辑 / 视角|' + '|'.join(label for label, _ in columns) + '|',
              '|---|' + '---|' * len(columns)]
    for case in after['cases']:
        old = oldcases[casekey(case)]
        if abs(old['scale'] - case['scale']) > 1e-6: raise ValueError('Scale mismatch')
        label = ('行政' if case['display'] == 'administrative' else '政治') + ' / '
        label += ('地区' if case['region'] else '精细') + ' / '
        label += {'world': '世界', 'europe': '欧洲', 'close': '近景'}[case['extent']]
        lines.append('|' + label + '|' + '|'.join(change(value(old, path), value(case, path))
                                                for _, path in columns) + '|')
    lines.append('')
lines += ['|压力测试|v0.8.3 起始 → 末尾|v0.8.4 起始 → 末尾|', '|---|---|---|']
for name, path in [('私有MiB', 'memory.private_mb'), ('工作集MiB', 'memory.working_set_mb'),
                   ('场景图元', 'scene_items'), ('文字路径', 'text_paths'),
                   ('字形路径', 'glyph_paths'), ('整词路径', 'word_paths'), ('视口布局', 'layouts')]:
    rows = [f"{value(data['stress'][0], path)} → {value(data['stress'][-1], path)}" for data in (before, after)]
    lines.append(f'|{name}|{rows[0]}|{rows[1]}|')
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text('\n'.join(lines) + '\n', encoding='utf-8')
print(args.output)
