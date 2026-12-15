# Bản vá chất lượng rà soát V5

Áp dụng trên chương trình đã tích hợp các bản vá Word Navigation V1–V4. Sao lưu mã nguồn, đóng ứng dụng (bao gồm AI worker), giải nén ZIP vào thư mục gốc ứng dụng, chấp nhận thay thế file. Không thay đổi cấu hình, cơ sở dữ liệu, model, UI hoặc các module Word COM của V4. Không cài thêm thư viện.

## File thay thế
- engine.py: ngữ cảnh lân cận, cache theo phiên bản, kiểm định ứng viên theo toàn đoạn, kiểm tra thay từ chính tả quá xa, không giữ lỗi ngữ pháp khi đoạn đã đổi.
- engine_edits.py: prompt bổ sung, phép thêm/xóa token liên tiếp, mở rộng anchor lỗi thiếu từ và preview chỉ đánh dấu từ thực sự thay đổi.
- session_ai.py: thông báo chế độ dự phòng bảo thủ và chuyển thông tin từ điển vào luồng chính tả.
- spelling.py: nhận thống kê giới hạn token, ghi log không lưu nội dung.
- spelling_worker.py: không đưa input quá giới hạn vào model; không dùng đầu ra bị giới hạn token hoặc thiếu EOS làm đề xuất sửa.

## File mới
- grammar_checks.py: kiểm định cấu trúc, dấu câu, vùng nguồn, nội dung lặp liền kề, từ/số liệu nhạy cảm ngữ nghĩa, log.
- grammar_review.py: kiểm định lần hai bằng Ollama local; dự phòng bằng quy tắc bảo thủ.
- tests/test_grammar_quality.py: 25 test bổ sung.

## Kiểm tra trên Windows PowerShell

```powershell
.\.venv\Scripts\python.exe -m compileall -q engine.py engine_edits.py grammar_checks.py grammar_review.py session_ai.py spelling.py spelling_worker.py tests
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe app.py
```

Kết quả kỳ vọng khi đã có đầy đủ các test V1–V4: 79 test, OK. Không xóa các test cũ. Sau khi mở chương trình, nạp lại file Word hoặc chọn Rà lại. Không cần xóa từ điển cá nhân; cache của Scanner nằm trong RAM.

## Theo dõi log

```powershell
Get-Content .\logs\proofreading.log -Tail 50 -Wait
```

`DUPLICATED_CONTEXT`: đề xuất chèn lại nội dung đã có liền kề.
`SOURCE_SPAN`, `PARTIAL_WORD`: phạm vi không đúng văn bản nguồn.
`NOT_PURE_WORD_EDIT`, `PUNCTUATION_OR_SPACING_CHANGED`, `FULL_TEXT_DELTA`: thao tác không phải phép thêm/xóa từ hợp lệ.
`PROTECTED_MEANING`: tác động từ phủ định, nghĩa vụ hoặc phạm vi được bảo vệ.
`ANCHOR_CLIPPED`, `ANCHOR_TOO_LONG`: chưa thể tạo phạm vi đầy đủ trong segment.
`GRAMMAR_NOT_CONFIRMED`: model kiểm định không xác nhận.
`GRAMMAR_REVIEW_UNAVAILABLE`, `GRAMMAR_RULE_ONLY`: chế độ dự phòng bảo thủ.
`MODEL_TOKEN_LIMIT`: input/output quá dài đã bị bỏ qua an toàn.
`SCAN_BATCH`: model, số segment và ứng viên.

Không ghi văn bản gốc, đề xuất AI hoặc đường dẫn tài liệu vào log proofreading. Log tối đa 2 MB/file, 3 bản xoay vòng. Log Word Navigation vẫn độc lập.

## Thay đổi chính sách và giới hạn

- Ưu tiên precision hơn recall; chỉ nhận một dải thêm/xóa liên tiếp tối đa 8 token từ. Không tự ý sửa phủ định, dấu câu, số liệu hoặc từ thể hiện nghĩa vụ/phạm vi trong nhóm được bảo vệ.
- Ollama kiểm định lại toàn đoạn bằng một lần gọi riêng. Đây là cùng model nếu cấu hình chỉ có một model Ollama, không phải một bộ kiểm định độc lập về trọng số. Có thể làm tăng thời gian rà.
- Khi chọn ViT5 độc lập hoặc không có LLM kiểm định, chỉ công bố mẫu lặp liền kề và hai mẫu thiếu từ cụ thể (`một những`, `thành lập chức kinh tế`) nếu model có đề xuất phù hợp; không phải bộ quy tắc ngữ pháp tiếng Việt đầy đủ. Các đoạn dài trên 1.800 ký tự cũng được xử lý theo hướng bảo thủ nếu không đủ ngữ cảnh cho kiểm định. Không tự tạo lỗi chỉ từ quy tắc.
- Mệnh đề thiếu từ phải nằm đầy đủ trong segment, tối đa 420 ký tự. Các trường hợp bị cắt được bỏ qua; có thể giảm recall ở câu dài.
- Các đề xuất chính tả có khả năng đổi nghĩa mà không có kiểm định LLM được giữ theo chính sách cũ nhưng bổ sung lý do chưa kiểm định ngữ cảnh; người dùng cần xác nhận.
- 79 test Python trên Linux 3.13.5 (54 hồi quy + 25 mới), sử dụng dữ liệu văn bản và model/COM giả lập. Không chạy được model thật hoặc Microsoft Word COM trên Windows trong môi trường này. Không có số đo precision/recall hay thời gian suy luận thực tế. File mẫu dùng để xây dựng test từ câu trong tài liệu và ảnh lỗi; không sửa file DOC gốc.
