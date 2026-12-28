"""Xuất kết quả kiểm tra thể thức ra JSON / Export a formatting check to JSON."""
from collections import Counter
from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path

from standards.profile_loader import rules_hash


def build_report(result):
    """Báo cáo gồm phiên bản và hash để truy lại đúng quy tắc, đúng tệp / Traceable to exact rules and file."""
    profile, package = result.profile, result.model.package
    return {
        "report_version": 1,
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "document": {"name": package.path.name, "sha256": package.sha256, "signed": package.signed,
                     "kind": result.kind, "suggested_kind": result.suggested_kind,
                     "suggested_profile": result.suggested_profile},
        "profile": {"id": profile["id"], "name": profile["name"], "reference": profile["reference"],
                    "version": profile["version"], "status": profile["status"], "enabled": profile["enabled"],
                    "rules_sha256": rules_hash(profile), "approved_by": profile["approval"]["by"],
                    "approved_on": profile["approval"]["date"]},
        "can_fix": result.can_fix,
        "summary": result.summary,
        "roles": dict(Counter(match.role for match in result.matches)),
        "unknown_blocks": [block.id for block, match in zip(result.model.blocks, result.matches, strict=True)
                           if match.role == "unknown"],
        "notes": list(result.notes),
        "issues": [asdict(issue) for issue in result.issues],
        "disclaimer": "Kết quả hỗ trợ rà soát, không thay thế việc thẩm định thể thức của người có thẩm quyền.",
    }


def export_report(result, path):
    """Ghi báo cáo; chỉ nhận đuôi .json để không đè nhầm tài liệu / JSON only, so a document is never overwritten."""
    path = Path(path)
    if path.suffix.lower() != ".json":
        raise ValueError("Báo cáo phải có đuôi .json.")
    path.write_text(json.dumps(build_report(result), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
