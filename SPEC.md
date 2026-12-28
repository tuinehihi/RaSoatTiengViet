# ĐẶC TẢ KỸ THUẬT — RÀ SOÁT TIẾNG VIỆT
Phiên bản 1.0-draft | 28/12/2026

## 1. Mục tiêu và phạm vi
Bổ sung kiểm tra và hiệu chỉnh thể thức DOCX vào chương trình hiện hữu, độc lập với luồng rà soát tiếng Việt. Không tái tạo toàn bộ tài liệu từ template. Không thay thế engine chính tả hiện tại. Giữ nguyên nguồn, hình ảnh, dấu, chữ ký và cấu trúc nội dung; xuất bản sao mới. Không sửa trực tiếp tài liệu đã ký số; cảnh báo bản hiệu chỉnh không còn giá trị xác thực của chữ ký gốc. Không truyền dữ liệu ra mạng.

## 2. Chuẩn và quản trị quy tắc
Người dùng chọn một trong bốn profile: nd30 (Hành chính, NĐ 30/2020/NĐ-CP), tt68 (Quân đội, TT 68/2023/TT-BQP), hd05 (Đảng, HD 05-HD/VPTW), qd207 (Mặt trận, QĐ 207/QĐ-MTTW-BTT). AI chỉ gợi ý hệ thống và loại văn bản, không tự đổi lựa chọn. Nếu nhận diện không khớp, cảnh báo và dừng tự sửa; yêu cầu kiểm duyệt. Các JSON đi kèm là baseline chưa được phê duyệt, không phải toàn bộ quy định. Tất cả đang disabled; TT68 khóa do thiếu nguồn toàn văn/phụ lục được phép sử dụng. Không kế thừa NĐ30 thay thế. Chỉ kích hoạt profile sau khi đối chiếu nguồn chính thức và kiểm duyệt. Không yêu cầu agent tự tìm tài liệu hạn chế lưu hành trên mạng.

Mỗi rule phải có id ổn định, profile/version, citation (văn bản, điều/khoản/phụ lục/trang), phạm vi loại văn bản, role, điều kiện áp dụng, ngoại lệ, giá trị hợp lệ, giá trị mặc định, severity và chính sách sửa. Phân biệt range với default: giá trị đang hợp lệ không bị chỉnh. Thiếu căn cứ => unverified, không tự sửa. Rule có phiên bản, ngày hiệu lực và hash; lưu phiên bản vào báo cáo. Không hard-code quy định trong UI.

## 3. Yêu cầu chức năng
| ID | Yêu cầu |
|---|---|
| RV-01 | Giữ luồng chính tả hiện hữu; thêm lựa chọn chuẩn và chế độ chính tả/thể thức/cả hai. |
| RV-02 | Chọn loại văn bản hoặc xác nhận gợi ý; hỗ trợ ít nhất văn bản có tên loại và công văn; loại đặc thù chưa hỗ trợ chỉ báo cáo. |
| RV-03 | Đọc DOCX theo section, paragraph, run, table, header/footer, numbering, field và styles. |
| RV-04 | Phân loại thành phần thể thức bằng cấu trúc, regex, vị trí, định dạng; AI local chỉ xử lý trường hợp chưa rõ. |
| RV-05 | Kiểm tra khổ giấy, chiều giấy, lề, font, cỡ, màu, in hoa/đậm/nghiêng, căn chỉnh, thụt đầu dòng, giãn dòng/đoạn, phân cấp, số trang và định dạng riêng từng role. |
| RV-06 | Kiểm tra sự hiện diện/vị trí các thành phần, số ký hiệu, ngày tháng, căn cứ, nơi nhận, quyền hạn ký; thiếu hoặc mơ hồ chỉ cảnh báo, không tự bổ sung. |
| RV-07 | Hiển thị lỗi theo vị trí, thực tế, yêu cầu, căn cứ, đề xuất sửa, mức độ, độ tin cậy; lọc theo nhóm và chọn từng lỗi. |
| RV-08 | Sửa đúng thuộc tính sai trên bản sao; xem trước, hoàn tác, lưu DOCX mới; không phá nội dung/hình ảnh/field/section. |
| RV-09 | Xuất báo cáo JSON; kiểm tra lại sau sửa; phân biệt pass/fail/review/not_applicable/unverified. |
| RV-10 | Xử lý offline, không phụ thuộc GPU; kiểm tra tương thích môi trường hiện tại trước khi thêm thư viện. |

## 4. Luồng xử lý
DOCX → kiểm tra tính hợp lệ và chữ ký số → chọn profile/type → đọc OOXML → resolve effective formatting → phân loại role → kiểm tra chính tả và thể thức độc lập → hợp nhất kết quả → người dùng chọn sửa → áp dụng patch → validate lại → xuất bản sao + báo cáo.

Effective formatting phải xét direct formatting, paragraph/character styles, basedOn, docDefaults, numbering, table styles, theme font và section. Dùng đơn vị chuẩn mm/pt; quy đổi twip, half-point, EMU theo đúng thuộc tính. Không coi giá trị null là vi phạm khi được kế thừa. Kiểm tra mọi section, header/footer linked-to-previous, first/even page; nhận diện PAGE field thay vì chỉ tìm số in thường. Bố cục thực tế không xác định được từ XML phải đánh dấu review hoặc dùng renderer local đã có; không giả định vị trí hiển thị.

## 5. Vai trò thành phần
agency_parent, agency_issuer, national_header, motto, document_number, issue_place_date, document_type, subject, letter_subject, addressee, legal_basis, heading, paragraph, list, table, caption, recipient, signer_authority, signer_role, signer_rank, signer_name, official_seal, handwritten_signature, security_mark, urgency_mark, appendix, page_number, unknown.
Định danh role theo block và có confidence; trường unknown không tự sửa. Không thay nội dung quốc hiệu, số hiệu, cơ quan, ngày tháng, họ tên, số liệu hoặc thẩm quyền ký nếu chưa được người dùng duyệt. Không xóa bất kỳ dấu/chữ ký nào trong chương trình này.

## 6. Hợp đồng dữ liệu và API nội bộ
```json
{"issue_id":"i-001","rule_id":"nd30.margin.left","profile_version":"draft","location":{"part":"word/document.xml","section":0,"block_id":"p-12"},"role":"paragraph","observed":25,"expected":{"min":30,"max":35,"unit":"mm"},"suggested":30,"status":"fail","severity":"warning","confidence":1.0,"fix_kind":"format_only","source_ref":"NĐ30, Phụ lục I","selected":false}
```
Interface đề xuất (thích nghi với codebase): load_profile(id), inspect_document(path), classify_blocks(document), validate(document, profile), preview_patch(issues), apply_patch(copy, selected_ids), export_report(result). Patch có old/new, target, rule_id; kiểm tra precondition trước sửa để tránh sửa nhầm khi tài liệu đổi; giữ bản gốc để rollback. Không dùng LLM đo lề/font hay sinh XML tự do.

## 7. UI và module
Tận dụng UI hiện tại; thêm dropdown chuẩn, loại văn bản, chế độ kiểm tra; badge trạng thái profile, cảnh báo không khớp; tab lỗi ngôn ngữ/thể thức; xem trước before/after; chọn sửa từng mục hoặc tất cả lỗi format-only đã xác minh. Không cho chọn sửa hàng loạt lỗi nội dung/role chưa chắc. Không thay đổi UX ngoài phạm vi.
Module gợi ý: standards/profile_loader, standards/roles, standards/ooxml_inspector, standards/validator, standards/patcher, adapters/review_adapter, tests/standards. Ưu tiên reuse thay vì ép cấu trúc thư mục mới.

## 8. Phân kỳ và phân công AI/script
P0 AI: khảo sát repo, luồng hiện tại, dependency, AGENTS.md, test baseline, lập bản đồ file ảnh hưởng. P1 AI + script: kiểm duyệt nguồn/rule và schema; script kiểm tra schema/hash/đơn vị. P2 script: OOXML inspector, validator, patcher, fixture tests. P3 AI: classifier fallback, thiết kế UI; script tích hợp adapter và regression. P4 script: kiểm tra diff OOXML, bảo toàn nội dung/ảnh/field, benchmark; AI đánh giá lỗi và báo cáo. Trước khi thực thi script, trình bày script và chờ OK theo quy tắc dự án. Không thay kiến trúc hoặc dependency lớn nếu chưa được duyệt.

## 9. Nghiệm thu
- Profile thiếu nguồn hoặc disabled không cho phép tự sửa; không giả vờ đạt chuẩn.
- Fixture mỗi profile đã duyệt có trường hợp đúng, sai min/max, ngoại lệ, style kế thừa, nhiều section, số trang đầu/đôi, bảng và phụ lục.
- Văn bản hợp lệ không bị thay đổi định dạng; các patch chỉ tác động thuộc tính được chọn; không phát sinh lỗi mới trên tập golden.
- Nội dung không chọn sửa giữ nguyên; đối chiếu số liệu, tên, ngày, bảng, hình ảnh, hyperlinks, field, dấu/chữ ký. Bản gốc hash không đổi. Undo và rerun idempotent.
- Chính tả hiện tại chạy như baseline; không có regression chức năng; chạy offline Windows 10/11; kiểm tra bản xuất trong Word khi có môi trường.
- Báo cáo thực tế số lỗi đúng/sai, thời gian, RAM, test pass/fail, trường hợp chưa hỗ trợ; không tuyên bố đạt chuẩn pháp lý tuyệt đối.

## 10. Giới hạn hiện tại
Chưa có repo, chưa xác minh lại toàn văn quy định trong lượt tách đặc tả này. JSON là tài sản kế thừa VDSE v0.1, chỉ phục vụ phát triển/kiểm duyệt. TT68 chưa có rule hoàn chỉnh. Không có kết quả tích hợp hoặc benchmark thực tế.
