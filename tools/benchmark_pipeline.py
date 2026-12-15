"""Measure pipeline overlap with simulated inference and review latency."""
import argparse
import json
import sys
from pathlib import Path
# Cho phép chạy trực tiếp từ thư mục tools / Allow running this script directly from tools/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from statistics import median
from threading import Event
from time import perf_counter,sleep
from checker.scan_pipeline import prefetch


def measure(count,detect_ms,review_ms,parallel):
    def detect(batch):
        sleep(detect_ms/1000)
        return batch[0]
    start=perf_counter()
    result=[]
    for _,value in prefetch(([i] for i in range(count)),detect,Event(),enabled=parallel):
        sleep(review_ms/1000)
        result.append(value)
    assert result==list(range(count))
    return perf_counter()-start


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--batches',type=int,default=24)
    parser.add_argument('--detect-ms',type=float,default=20)
    parser.add_argument('--review-ms',type=float,default=15)
    parser.add_argument('--repeats',type=int,default=3)
    args=parser.parse_args()
    if args.batches<1 or args.repeats<1 or min(args.detect_ms,args.review_ms)<0:
        parser.error('Positive batch/repeat counts and nonnegative delays required.')
    sequential,parallel=[],[]
    for _ in range(args.repeats):
        sequential.append(measure(args.batches,args.detect_ms,args.review_ms,False))
        parallel.append(measure(args.batches,args.detect_ms,args.review_ms,True))
    a,b=median(sequential),median(parallel)
    print(json.dumps({'simulation':True,'batches':args.batches,'repeats':args.repeats,
          'detect_ms':args.detect_ms,'review_ms':args.review_ms,'sequential_s':a,'prefetch_s':b,
          'speedup':a/b,'latency_reduction_pct':100*(a-b)/a,
          'note':'Synthetic independent wait times only; not a model or Word benchmark.'},indent=2))

if __name__=='__main__': main()
