# Bảng đối chiếu quy tắc NĐ30 (chờ duyệt)

Profile `rules/nd30.json`, phiên bản 0.2.0-draft. Chưa quy tắc nào được bật.

Nguồn: [PDF ký số NĐ 30/2020/NĐ-CP](https://datafiles.chinhphu.vn/cpp/files/vbpq/2020/03/30.signed.pdf), đọc bằng OCR. "Trang" là số trang của tệp PDF. Mọi căn cứ thuộc Phụ lục I, Phần I; viết tắt "II.1a" là Mục II, khoản 1, điểm a.

Cách duyệt: mở PDF ở trang đã ghi, so cột "Quy định", rồi điền `Đạt`, `Sửa` hoặc `Bỏ` vào cột cuối.

## 1. Trang và phông chữ

| Quy tắc | Quy định | Mặc định khi sửa | Tự sửa | Căn cứ | Trang | Duyệt |
|---|---|---|---|---|---|---|
| `page.paper` | A4 210 × 297 mm, dọc; ngang khi có bảng biểu không tách phụ lục | – | Không | I.1, I.2 | 21 | |
| `page.margins` | Trên, dưới 20–25; trái 30–35; phải 15–20 mm | 20, 20, 30, 15 | Có | I.3 | 21 | |
| `text.font` | Times New Roman, màu đen | Như quy định | Có | I.4 | 21 | |
| `page_number` | Số Ả Rập từ 1, cỡ 13–14, đứng, giữa lề trên, ẩn trang đầu | 13 | Cỡ, nghiêng, căn chỉnh | I.7; V.14 | 21 | |

## 2. Phần đầu văn bản

| Quy tắc | Quy định | Mặc định khi sửa | Tự sửa | Căn cứ | Trang | Duyệt |
|---|---|---|---|---|---|---|
| `national_header` | In hoa, 12–13, đứng, đậm, phía trên bên phải | 12 | Cỡ, đậm, nghiêng | II.1a; V.1 | 21 | |
| `motto` | In thường, 13–14, đứng, đậm, canh giữa; dòng đơn; kẻ dưới dài bằng dòng chữ | 13 | Cỡ, đậm, nghiêng | II.1b, 1c; V.1 | 21 | |
| `agency_parent` | In hoa, 12–13, đứng | 12 | Cỡ, đậm, nghiêng | II.2b; V.2 | 22 | |
| `agency_issuer` | In hoa, 12–13, đứng, đậm, canh giữa; kẻ dưới dài 1/3–1/2 dòng chữ | 12 | Cỡ, đậm, nghiêng | II.2b; V.2 | 22 | |
| `document_number` | "Số:" cỡ 13, đứng, canh giữa; số nhỏ hơn 10 thêm số 0 | 13 | Cỡ, nghiêng | II.3c; V.3 | 23 | |
| `issue_place_date` | In thường, 13–14, nghiêng, canh giữa; ngày nhỏ hơn 10 và tháng 1, 2 thêm số 0 | 13 | Cỡ, nghiêng | II.4b, 4c; V.4 | 23 | |
| `document_type` | In hoa, 13–14, đứng, đậm, canh giữa | 14 | Cỡ, đậm, nghiêng, căn chỉnh | II.5b; V.5a | 24 | |
| `subject` | In thường, 13–14, đứng, đậm, canh giữa; kẻ dưới dài 1/3–1/2 | 14 | Cỡ, đậm, nghiêng, căn chỉnh | II.5b; V.5a | 24 | |
| `letter_subject` | Sau "V/v", in thường, 12–13, đứng, canh giữa, cách số ký hiệu 6 pt | 12 | Cỡ, đậm, nghiêng | II.5b; V.5b | 24 | |
| `consistency.header_sizes` | Cỡ Quốc hiệu, Tiêu ngữ, ngày tháng: 13-14-14 hoặc 12-13-13 (ví dụ trong quy định) | – | Không | V, chú thích 1 | 32 | |

## 3. Nội dung

| Quy tắc | Quy định | Mặc định khi sửa | Tự sửa | Căn cứ | Trang | Duyệt |
|---|---|---|---|---|---|---|
| `legal_basis` | In thường, nghiêng, 13–14; cuối dòng dấu chấm phẩy, dòng cuối dấu chấm | 14 | Cỡ, nghiêng | II.6a | 24 | |
| `heading.part_label` | Phần, Chương: in thường, 13–14, đứng, đậm, giữa, số La Mã | 14 | Cỡ, đậm, nghiêng, căn chỉnh | II.6đ; V.6 | 25 | |
| `heading.part_title` | In hoa, 13–14, đứng, đậm, giữa | 14 | Như trên | II.6đ; V.6 | 25 | |
| `heading.section_label` | Mục, Tiểu mục: in thường, 13–14, đứng, đậm, giữa, số Ả Rập | 14 | Như trên | II.6đ; V.6a | 25 | |
| `heading.section_title` | In hoa, 13–14, đứng, đậm, giữa | 14 | Như trên | II.6đ; V.6a | 25 | |
| `heading.roman_section` | Mục I, II, III: 13–14, đứng, đậm. **OCR không rõ in hoa hay in thường** | 14 | Cỡ, đậm, nghiêng | V.6b | 33 | |
| `heading.article` | Điều: in thường, cỡ bằng lời văn, đứng, đậm, lùi 1 hoặc 1,27 cm | Theo lời văn; 1,27 cm | Cỡ, đậm, nghiêng, thụt | II.6đ; V.6a | 25 | |
| `heading.clause_title` | Khoản có tiêu đề: in thường, cỡ bằng lời văn, đứng, đậm | Theo lời văn | Cỡ, đậm, nghiêng | II.6đ; V.6 | 25 | |
| `paragraph` | 13–14, đứng, canh đều; lùi 1 hoặc 1,27 cm; giãn đoạn từ 6 pt; giãn dòng 1–1,5 | 14; 1,27 cm; 6 pt; 1,15 | Tất cả, trừ nghiêng | II.6e; V.6 | 25 | |

## 4. Chữ ký và nơi nhận

| Quy tắc | Quy định | Mặc định khi sửa | Tự sửa | Căn cứ | Trang | Duyệt |
|---|---|---|---|---|---|---|
| `signer_authority` | TM., Q., KT., TL., TUQ.: in hoa, 13–14, đứng, đậm | 14 | Cỡ, đậm, nghiêng | II.7b, 7đ; V.7 | 26 | |
| `signer_role` | In hoa, 13–14, đứng, đậm | 14 | Cỡ, đậm, nghiêng | II.7đ; V.7 | 26 | |
| `signer_name` | In thường, 13–14, đứng, đậm, giữa so với chức vụ | 14 | Cỡ, đậm, nghiêng | II.7đ; V.7 | 27 | |
| `addressee` | Kính gửi: in thường, 13–14, đứng | 14 | Cỡ, nghiêng | II.9d; V.8a | 28 | |
| `recipient.label` | "Nơi nhận:" in thường, 12, nghiêng, đậm, sát lề trái | 12 | Cỡ, đậm, nghiêng, căn chỉnh | II.9d; V.8b | 28 | |
| `recipient.list` | In thường, 11, đứng, sát lề trái; cuối dòng dấu chấm phẩy, dòng Lưu dấu chấm | 11 | Cỡ, nghiêng, căn chỉnh | II.9d; V.8b | 28 | |

## 5. Thành phần khác

| Quy tắc | Quy định | Mặc định khi sửa | Tự sửa | Căn cứ | Trang | Duyệt |
|---|---|---|---|---|---|---|
| `appendix.label` | In thường, 14, đứng, đậm, giữa; số La Mã khi có từ hai phụ lục | 14 | Cỡ, đậm, nghiêng, căn chỉnh | III.1a, 1b; V.9 | 28 | |
| `appendix.title` | In hoa, 13–14, đứng, đậm, giữa | 14 | Như trên | III.1b; V.9 | 28 | |
| `appendix.reference` | "Kèm theo…": in thường, 13–14, nghiêng, giữa | 14 | Cỡ, nghiêng, căn chỉnh | III.1c | 28 | |
| `appendix.page_number` | Đánh số trang riêng từng phụ lục | – | Không | III.1đ | 29 | |
| `urgency_mark` | In hoa, 13–14, đứng, đậm | – | Không | III.2b; V.10 | 29 | |
| `circulation_mark` | In hoa, 13–14, đứng, đậm | – | Không | III.2c; V.13 | 30 | |
| `drafter_code` | Cỡ 11, đứng | 11 | Cỡ, nghiêng | III.3; V.11 | 30 | |
| `contact_details` | In thường, 11–12, đứng | 11 | Cỡ, nghiêng | III.4; V.12 | 30 | |

## 6. Điểm do người soạn quy tắc chọn, cần quyết định

Những điểm này không có nguyên văn trong quy định.

1. **Mặc định khi sửa.** Quy định chỉ cho khoảng. Giá trị mặc định lấy từ profile cũ, chỉ dùng khi giá trị hiện tại sai.
2. **Cơ quan chủ quản không đậm.** Quy định chỉ ghi "kiểu chữ đứng".
3. **Ngoại lệ màu và phông chữ** cho hyperlink và phông ký hiệu (dấu đầu dòng).
4. **Chữ nghiêng trong lời văn chỉ báo**, tránh xóa phần nhấn mạnh có chủ ý.
5. **Trang ngang không kiểm lề**, vì quy định không nêu riêng.
6. **Dung sai 0,1 mm** để bù làm tròn đơn vị của Word.
7. **HÒA và HOÀ** đều được chấp nhận trong Quốc hiệu.

## 7. Chưa đưa vào quy tắc

- Sơ đồ bố trí các ô (trang 31): OCR không đọc được.
- Kích thước khung dấu khẩn, dấu mật, hình ảnh con dấu và chữ ký số.
- Thể thức bản sao (Phần II) và viết hoa, viết tắt (Phụ lục II, III).
- Đúng sai của thẩm quyền ký, tên cơ quan, địa danh, số hiệu.

## 8. Schema tóm tắt

| Trường | Ý nghĩa |
|---|---|
| `checks` | Mỗi thuộc tính có đúng một kiểu: `equals`, `values` (giá trị rời), `min`/`max` (khoảng) hoặc `same_as` (bằng vai trò khác) |
| `default` | Giá trị dùng khi sửa; phải nằm trong giá trị hợp lệ |
| `fix` | Thuộc tính được phép tự sửa. Nội dung chữ, chữ hoa và cấu trúc không bao giờ nằm trong danh sách này |
| `citation` | Điều khoản và số trang, bắt buộc |
| `applies_to`, `when`, `exceptions` | Loại văn bản, điều kiện và ngoại lệ |
| `required` | Thiếu thành phần thì cảnh báo, không tự thêm |
| `status` | `draft`, `approved`, `rejected` cho từng quy tắc |
| `approval` | Người duyệt, ngày và hash. Sửa quy tắc sau khi duyệt làm hash lệch và profile tự khóa |
