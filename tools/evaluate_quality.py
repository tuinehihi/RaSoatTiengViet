"""Evaluate synthetic gold edits using rules, local Ollama, or a local Seq2Seq model."""
import argparse
import json
import sys
from pathlib import Path
# Cho phép chạy trực tiếp từ thư mục tools / Allow running this script directly from tools/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from threading import Event
from time import perf_counter
from checker.engine import Edit, Scanner
from documents.sources import Document, paragraphs
from language.language_quality import rule_candidates, canonical_grammar, edit_identity, resolve_conflicts
from language.quality_metrics import Evaluation, effect_set
from ai.spelling import make_corrector, VIT5_MODEL

ROOT=Path(__file__).resolve().parents[1]


def evaluate(args):
    evaluator=Evaluation()
    worker=make_corrector(ROOT,ROOT/'ai'/'spelling_worker.py') if args.mode=='local' else None
    scanner=Scanner()
    details=[]
    try:
        for line in Path(args.dataset).read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            case=json.loads(line)
            text=case['text']
            part,=paragraphs(text)
            if text != part.text:
                raise ValueError('Dataset must use normalized, single-paragraph source text.')
            gold=set()
            for item in case['edits']:
                edit=Edit(item['kind'],item['original'],item['suggestion'],'gold',item['start'])
                if text[edit.start:edit.start+len(edit.original)] != edit.original:
                    raise ValueError('Invalid gold anchor: '+case['id'])
                gold.add(edit_identity(edit))
            start=perf_counter()
            rows=[]
            if args.mode=='rules':
                rows=[(part,e) for edit in rule_candidates(text,Edit) if (e:=canonical_grammar(text,edit)) is not None]
            else:
                doc=Document(case['id'],case['id'],(part,))
                def publish(done,total,current,reviewed=()):
                    rows[:]=current
                scanner.scan(doc,args.model,Event(),publish,corrector=worker,
                             missing_only=bool(worker and args.model==VIT5_MODEL),
                             spelling_only=bool(worker and args.model!=VIT5_MODEL),
                             spelling_reviewer=args.reviewer)
            predicted=effect_set(resolve_conflicts(rows))
            elapsed=perf_counter()-start
            evaluator.add(gold,predicted,elapsed)
            details.append({'id':case['id'],'tp':len(gold&predicted),'fp':len(predicted-gold),'fn':len(gold-predicted)})
    finally:
        if worker:
            worker.close()
    result=evaluator.report()
    result.update({'mode':args.mode,'model':args.model if args.mode!='rules' else None,'dataset':Path(args.dataset).name,
                   'note':'Exact span and edit effects; synthetic seed fixtures are not a representative Vietnamese benchmark.',
                   'details':details})
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode',choices=('rules','ollama','local'),default='rules')
    parser.add_argument('--model',default='qwen3.5:4b')
    parser.add_argument('--reviewer',default=None)
    parser.add_argument('--dataset',default=str(ROOT/'benchmarks'/'vi_seed.jsonl'))
    parser.add_argument('--output',default=None)
    args=parser.parse_args()
    if args.mode=='local' and args.model not in ('bartpho','nom','nrl','protonx','vit5'):
        parser.error('--mode local requires bartpho, nom, protonx or vit5')
    result=json.dumps(evaluate(args),ensure_ascii=False,indent=2)
    if args.output:
        Path(args.output).write_text(result,encoding='utf-8')
    print(result)

if __name__=='__main__': main()
