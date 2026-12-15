"""Cập nhật ứng dụng từ GitHub Release / Update the app from GitHub Releases.

version  : phiên bản hiện tại và kho phát hành / current version and release repository.
manifest : đọc manifest, so phiên bản, chọn thành phần cần tải / parse manifest, compare versions, pick components.
github   : gọi API GitHub và tải tệp có kiểm SHA-256 / GitHub API calls and SHA-256 checked downloads.
service  : luồng kiểm tra, tải, chạy script thay tệp / check, download and hand-off to the apply script.
"""
