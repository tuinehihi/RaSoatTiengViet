"""Conservative, environment-controlled runtime settings for offline deployment."""
from dataclasses import dataclass
import os

def integer(name, default, low, high):
    try:
        return max(low, min(high, int(os.environ.get(name, default))))
    except (ValueError, TypeError):
        return default

@dataclass(frozen=True)
class Options:
    cpu_threads: int
    local_batch: int
    prefetch: bool
    device: str
    idle_seconds: int
    strict_spelling: bool
    ollama_parallel: int
    token_budget: int
    # Thử nghiệm, mặc định tắt / Experimental, off by default.
    prefilter: bool
    scan_parallel: int

def options():
    # Two local workers can coexist; avoid oversubscribing office CPUs.
    cores = os.cpu_count() or 1
    device = os.environ.get('RSV_DEVICE', 'cpu').lower()
    return Options(integer('RSV_CPU_THREADS', min(4,max(1,cores//2)),1,32),
                   integer('RSV_LOCAL_BATCH',2,1,8),
                   os.environ.get('RSV_PREFETCH','1') != '0',
                   device if device in ('cpu','cuda','auto') else 'cpu',
                   integer('RSV_IDLE_SECONDS',45,5,600),
                   os.environ.get('RSV_STRICT_SPELL','0') == '1',
                   integer('RSV_OLLAMA_PARALLEL',1,1,2),
                   integer('RSV_TOKEN_BUDGET',1024,128,4096),
                   os.environ.get('RSV_PREFILTER','0') == '1',
                   integer('RSV_SCAN_PARALLEL',2,1,3))  # mặc định 2 tiến trình / default 2 workers
