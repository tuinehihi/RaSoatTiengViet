# Prompt triển khai — Rà soát tiếng Việt

Bạn là Senior Software Engineer chuyên Python, OOXML, NLP tiếng Việt và ứng dụng offline. Hãy nâng cấp repository Rà soát tiếng Việt hiện tại theo SPEC.md và rules/ đính kèm.

Mục tiêu: bổ sung kiểm tra và sửa thể thức DOCX theo chuẩn do người dùng chọn: Hành chính (NĐ30), Quân đội (TT68), Đảng (HD05), Mặt trận (QĐ207). Giữ nguyên chức năng chính tả và kiến trúc đang hoạt động. Không tái tạo tài liệu bằng template, không xóa hình dấu/chữ ký; chỉ sửa thuộc tính sai trên bản sao và theo lựa chọn người dùng.

1. Đọc AGENTS.md, SPEC.md, rules/, khảo sát repository và xác định pipeline, UI, entrypoint, dependencies, test hiện có. Không giả định stack hoặc đường dẫn.
2. Trình bày kế hoạch theo phase, file ảnh hưởng, tiêu chí nghiệm thu và phân loại bước AI hay script. Chưa sửa file hay chạy script; trình bày nội dung script và chờ tôi OK. Với thay đổi lớn hoặc dependency mới, xin duyệt trước.
3. Sau khi được duyệt, triển khai profile loader có version/citation/exception, OOXML inspector resolve effective formatting, role classifier, validator, patcher, adapter và UI. Rule engine xử lý phép đo xác định; AI local chỉ fallback phân loại/ngữ nghĩa. Không hard-code thông số trong UI.
4. Tách luồng rà soát chính tả và thể thức; hiển thị observed/expected/rule citation/location/severity/confidence, cho chọn lỗi và xem trước/hoàn tác. Không sửa giá trị đang hợp lệ; không tự thay thông tin nghiệp vụ. Bảo toàn styles, bảng, field, hyperlink, ảnh, dấu, chữ ký, section và bản gốc. Cảnh báo chữ ký số mất hiệu lực trên bản sửa.
5. Các JSON là baseline chưa được duyệt, không tự bật. TT68 khóa do thiếu nguồn được phép sử dụng; không sao chép NĐ30 để thay thế. Đối chiếu quy định và ghi căn cứ trước khi kích hoạt từng rule/profile. Chỉ báo cáo trường hợp chưa đủ căn cứ.
6. Chạy unit, integration, regression, golden DOCX, kiểm tra diff OOXML và idempotency sau khi được duyệt script. Kiểm tra Word/Windows offline nếu môi trường cho phép, đo baseline và kết quả thật. Không báo pass nếu chưa chạy.

Ràng buộc: offline 100%, CPU-first, tận dụng môi trường hiện tại; kiểm tra Python 3.11/3.14 nếu phù hợp dự án, không ép nâng cấp. Sửa tối thiểu, module hóa, reuse. Không truyền tài liệu ra ngoài, không sửa file gốc. Giao tiếp và báo cáo bằng tiếng Việt. Đầu ra cuối gồm danh sách file thay đổi, lý do, test pass/fail, metric, rủi ro, hướng dẫn rollback và phần chưa hoàn thành.

Bắt đầu chỉ với bước khảo sát và kế hoạch; không tự triển khai trước khi tôi duyệt.
