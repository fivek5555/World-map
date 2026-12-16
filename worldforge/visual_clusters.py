"""Derived display clusters only; exact source polygons and business data untouched."""
from collections import OrderedDict, deque
from dataclasses import dataclass
from time import perf_counter
from shapely import STRtree, make_valid, union_all
from .custom_geography import geometry
from .political_geometry import polygon_parts

@dataclass(frozen=True)
class Cluster:
    members: tuple
    shape: object

class VisualClusterCache:
    def __init__(self):
        self.entries=OrderedDict();self.hits=0;self.builds=0
    def build(self, features, ownership, excluded, namespace, cancelled=lambda:False):
        started=perf_counter();buckets={};before_hits=self.hits;before_builds=self.builds
        def check():
            if cancelled():raise InterruptedError('visual aggregation cancelled')
        for feature in features:
            if feature.feature_id in excluded:continue
            owner=ownership.get(feature.feature_id)
            # Unassigned modern countries remain useful display partitions, not political claims.
            key=(namespace,owner,feature.country_code if owner is None else '')
            buckets.setdefault(key,[]).append(feature)
        clusters=[];edges=hidden=nodes=0
        for key, members in sorted(buckets.items(),key=lambda x:str(x[0])):
            check();members=tuple(sorted(members,key=lambda f:f.feature_id));old=self.entries.get(key)
            same=old is not None and len(old[0])==len(members) and all(a is b for a,b in zip(old[0],members))
            if same:
                self.hits+=1;self.entries.move_to_end(key);groups,edge_count,hidden_count,node_count=old[1]
            else:
                self.builds+=1;parts=[];ids=[]
                for f in members:
                    check();shape=geometry(f)
                    if not shape.is_valid:shape=make_valid(shape)
                    for part in polygon_parts(shape):parts.append(part);ids.append(f.feature_id)
                tree=STRtree(parts);adj=[set() for _ in parts];edge_count=0
                for i,part in enumerate(parts):
                    check()
                    for raw_j in tree.query(part,predicate='intersects'):
                        j=int(raw_j)
                        if j<=i:continue
                        # No guessed snapping: overlaps and point contacts are not safe adjacency.
                        if part.intersection(parts[j]).area>1e-9:continue
                        if part.boundary.intersection(parts[j].boundary).length>1e-7:
                            adj[i].add(j);adj[j].add(i);edge_count+=1
                unused=set(range(len(parts)));groups=[];hidden_count=0;node_count=len(parts)
                # Immutable sort keys: every BFS starts at the smallest remaining
                # component. Sort once instead of rescanning all islands per seed.
                order = [(part.bounds, ids[i], i) for i, part in enumerate(parts)]
                for seed in sorted(unused, key=order.__getitem__):
                    if seed not in unused:
                        continue
                    check()
                    unused.remove(seed)
                    group=[seed];queue=deque([seed])
                    while queue and len(group)<8:
                        i=queue.popleft()
                        for j in sorted(adj[i],key=order.__getitem__):
                            if j not in unused:continue
                            unused.remove(j);group.append(j);queue.append(j)
                            if len(group)==8:break
                    shape=union_all([parts[i] for i in group])
                    if not shape.is_valid:raise ValueError('视觉聚合几何无效，保留原显示分组')
                    hidden_count+=sum(j in group for i in group for j in adj[i] if j>i)
                    groups.append(Cluster(tuple(sorted(set(ids[i] for i in group))),shape))
                value=(tuple(groups),edge_count,hidden_count,node_count)
                size=sum(len(c.shape.wkb) for c in groups)
                self.entries[key]=(members,value,size)
                while len(self.entries)>512 or sum(entry[2] for entry in self.entries.values())>128*1024*1024:
                    self.entries.popitem(last=False)
            clusters.extend(groups);edges+=edge_count;hidden+=hidden_count;nodes+=node_count
        return tuple(clusters),{'seconds':perf_counter()-started,'buckets_built':self.builds-before_builds,
            'buckets_hit':self.hits-before_hits,'source_components':nodes,'display_clusters':len(clusters),
            'shared_edges':edges,'hidden_shared_edges':hidden,'retained_shared_edges':edges-hidden,
            'cache_wkb_bytes':sum(entry[2] for entry in self.entries.values()),'cached_buckets':len(self.entries)}
