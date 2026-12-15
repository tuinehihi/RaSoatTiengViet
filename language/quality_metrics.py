"""Exact edit-effect metrics and per-kind aggregate scores."""
from dataclasses import replace
from math import ceil
from language.language_quality import edit_identity

KINDS = ('chinh_ta','thieu_tu','thua_tu')

def effect_set(rows):
    """Compare changes, not arbitrary display-anchor lengths."""
    return {edit_identity(replace(e,start=p.offset+e.start)) for p,e in rows if e.start is not None}


def scores(tp,fp,fn):
    precision = tp/(tp+fp) if tp+fp else None
    recall = tp/(tp+fn) if tp+fn else None
    f1 = 2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None
    return {'tp':tp,'fp':fp,'fn':fn,'precision':precision,'recall':recall,'f1':f1}


def percentile(values,p):
    if not values:
        return None
    return sorted(values)[max(0,ceil(len(values)*p)-1)]


class Evaluation:
    def __init__(self):
        self.counts = {kind:[0,0,0] for kind in KINDS}
        self.times = []
        self.clean_total = self.clean_false_positive = 0

    def add(self, expected, predicted, elapsed):
        for kind in KINDS:
            a = {x for x in expected if x[0]==kind}
            b = {x for x in predicted if x[0]==kind}
            count = self.counts[kind]
            for i,n in enumerate((len(a&b),len(b-a),len(a-b))):
                count[i]+=n
        if not expected:
            self.clean_total+=1
            self.clean_false_positive+=bool(predicted)
        self.times.append(elapsed)

    def report(self):
        total = [sum(c[i] for c in self.counts.values()) for i in range(3)]
        return {'cases':len(self.times),'micro':scores(*total),
                'by_kind':{kind:scores(*count) for kind,count in self.counts.items()},
                'clean_cases':self.clean_total,'clean_cases_with_fp':self.clean_false_positive,
                'clean_document_fp_rate':self.clean_false_positive/self.clean_total if self.clean_total else None,
                'p50_ms':1000*percentile(self.times,0.50) if self.times else None,
                'p95_ms':1000*percentile(self.times,0.95) if self.times else None,
                'total_s':sum(self.times)}
