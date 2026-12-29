# Rà soát tiếng Việt

Chạy **RaSoatTiengViet_setup.exe** trên Windows 10 hoặc 11 x64, rồi mở **Rà soát tiếng Việt** từ menu Start. Bộ cài có Python và thư viện chạy mô hình trong thư mục `runtime`, các mô hình và Tesseract trong `models`. Bộ cài tự bổ sung WebView2 Runtime nếu máy còn thiếu. Khi cần dùng Ollama, hãy cài Ollama và tải mô hình Ollama riêng. Tính năng theo dõi Word dùng Word bản cài.

Bản EXE đọc từ điển cá nhân trong cùng thư mục. Nếu chuyển sang cài trên máy mới và muốn giữ các cặp sửa đã học, hãy chép tệp `TuDienCaNhan.sqlite3` sang thư mục cài đặt mới. Bộ cài không mang theo từ điển hoặc cài đặt cá nhân của máy đóng gói.

Với mã nguồn, nhấp đúp **tools/MoUngDung.py** hoặc chạy `python tools/MoUngDung.py` tại thư mục ứng dụng. Bản này dùng Python 3.13 và cài thư viện ngoại tuyến từ thư mục `wheels`.

## Khi soạn trong Word

1. Mở tài liệu trong Microsoft Word bản cài trên Windows, rồi bấm **Theo dõi Word**.
2. Khi bạn gõ dấu cách hoặc dấu câu, chuyển con trỏ khỏi từ vừa sửa, hoặc tạm ngừng gõ khoảng 0,65 giây, ứng dụng đưa phần văn bản đã thay đổi vào lượt rà bằng mô hình. Đề xuất xuất hiện sau khi mô hình xử lý xong.
3. Bấm **Đến lỗi** để Word chọn vùng cần sửa. **Xem ngữ cảnh** mở câu chứa lỗi và **Sao chép** chép đề xuất.
4. Có thể mở **Cài đặt → Luôn nổi** để giữ cửa sổ rà soát cạnh Word.

## Áp dụng đề xuất

Bấm **Áp dụng** để sửa một vị trí trong Word. **Áp dụng tất cả** yêu cầu xác nhận và chỉ sửa các đề xuất Word đang hiển thị theo bộ lọc, có thể thuộc nhiều tài liệu. Ứng dụng sẽ mở tệp Word nếu cần và bỏ qua vùng không khớp, vùng chồng lấn hoặc tài liệu chỉ đọc. Với PDF, dùng **Sao chép**.

Kiểm tra kết quả trong Word, dùng **Ctrl+Z** để hoàn tác hoặc **Ctrl+S** để lưu từng tài liệu. Ứng dụng không tự lưu. Khi dùng **Nạp tệp** hoặc **Nạp thư mục**, kết quả rà dựa trên bản đã lưu.

## Rà soát thể thức

Chọn **Loại văn bản** trước khi rà. Ứng dụng kiểm tra thể thức cùng lúc với chính tả và hiện kết quả trong mục **Đề xuất** với nhãn **Thể thức**. Chỉ rà được tệp `.docx` và `.docm` đã lưu; tệp `.doc` cần lưu lại thành `.docx`.

- **Hành chính (NĐ 30/2020):** bộ quy tắc đang chờ duyệt. Kết quả ghi **chưa xác minh**, chỉ để tham khảo và chưa có nút sửa.
- **Quân đội, Đảng, Mặt trận:** chưa có bộ quy tắc nên chưa rà được thể thức. Chính tả vẫn rà như thường.

Khi bộ quy tắc đã được duyệt, **Áp dụng** trên thẻ thể thức lưu ra bản sao `<tên>_hieuchinh.docx` và giữ nguyên tệp gốc. Số trang có thể đổi, hãy xem lại bố cục và mục lục.

## Cập nhật ứng dụng

Khi mở ứng dụng có mạng hoặc khi kết nối trở lại, ứng dụng kiểm tra GitHub Releases. Chọn **Xem cập nhật** để đọc thông tin phiên bản mới hoặc **Để sau** để ẩn thông báo trong phiên này. Bạn cũng có thể vào **Cài đặt → Cập nhật → Kiểm tra**. Bản EXE chỉ tải và cài sau khi bạn xác nhận.

## Khi rà một tệp

Bấm **Nạp tệp** và dùng Ctrl hoặc Shift để chọn nhiều tệp. Bấm **Nạp thư mục** để quét cả thư mục con. Ứng dụng đọc `.docx`, `.docm`, `.doc` và `.pdf`, bỏ qua tệp tạm của Word. Kết quả hiển thị **Trang · Đoạn · Dòng** và thêm tên tài liệu khi nạp nhiều tệp. Ứng dụng dùng bố cục Word khi đọc được và dùng thứ tự dòng trích xuất với PDF. Dấu **—** cho biết dữ liệu vị trí chưa đọc được. Khi tệp được lưu đè, ứng dụng sẽ đọc lại phần thay đổi.

Tệp `.doc` cần Word bản cài. Đối với PDF dạng ảnh, **OCR PDF** dùng Tesseract và gói tiếng Việt `vie`. Với bản quét hoặc PDF nhiều cột, hãy đối chiếu đề xuất với trang gốc.

Ứng dụng ưu tiên `models/tesseract/tesseract.exe` và `models/tesseract/tessdata/vie.traineddata` nằm cạnh bản EXE. Giữ cùng các tệp DLL của Tesseract khi di chuyển thư mục.

## Từ điển cá nhân

Bấm vùng **Từ điển cá nhân** trong **Cài đặt** để mở danh sách. Bấm vào từ hoặc cụm từ để sửa tại chỗ. Nhấn **Enter** để lưu, **Esc** để hủy hoặc bấm **×** ở dòng cần xóa.

Khi ứng dụng thấy bạn thực sự thay từ hoặc cụm từ sai bằng đúng đề xuất chính tả trong cùng ngữ cảnh, nó tự lưu cặp sửa vào `TuDienCaNhan.sqlite3`. Với Word đang theo dõi, ứng dụng đọc cả nội dung chưa lưu. Với tệp đã nạp, hãy lưu tài liệu để ứng dụng nhận ra thay đổi. Sao chép đề xuất chỉ đưa nội dung vào bộ nhớ tạm.

Khi chọn Ollama cho chính tả, ứng dụng đưa cặp đã học phù hợp vào ngữ cảnh cho Ollama đánh giá. Các từ xác nhận đúng được bảo vệ với mọi lựa chọn chính tả. Xem số cặp đã lưu trong **Cài đặt**.

Nếu cách viết gốc đã đúng, bấm **Xác nhận đúng** trên đề xuất. Ứng dụng ẩn đề xuất rồi ghi nguyên cách viết gốc vào từ điển cá nhân. Ví dụ, xác nhận `ĐU/e` để giữ nguyên chữ viết tắt Đảng ủy Tiểu đoàn trong các lần rà sau. Nút **×** chỉ ẩn đề xuất trong phiên hiện tại.

## Mô hình rà lỗi

Trong **Cài đặt → Mô hình chính tả**, chọn **Nôm ONNX INT8**, **ProtonX TC v1.4**, **BARTpho tiếng Việt** hoặc **Ollama**. Ứng dụng mặc định dùng Nôm khi đã có trong thư mục `models` và ghi nhớ lựa chọn cho lần mở sau. BARTpho đọc từ `models/bartpho` và rà từng câu trên CPU. Bản cài dùng Python trong `runtime`. Bản mã nguồn dùng Python trong `.venv`. Lượt đầu sau khi mở ứng dụng hoặc đổi mô hình cần thời gian nạp trọng số.

Trong **Cài đặt → Mô hình tìm từ thiếu hoặc thừa**, chọn **Ưu tiên Ollama, dự phòng ViT5** để dùng Ollama khi có và ViT5 khi Ollama hoặc mô hình đã chọn không khả dụng. Ollama xét cấu trúc và nghĩa của cả câu. ViT5 ngoại tuyến nhận đề xuất chèn từ giữa câu giữ nguyên từ gốc và phát hiện trường hợp lặp liền nhau khi mô hình đề xuất bỏ từ. ViT5 bỏ qua các dòng tiêu đề hoặc tiêu ngữ viết hoa đứng riêng.

Để rà cả chính tả và từ thiếu khi không mở Ollama, chọn **Nôm ONNX INT8**, **ProtonX TC v1.4** hoặc **BARTpho tiếng Việt** ở mục chính tả. Nếu dùng Ollama, chọn tên mô hình đã cài trong mục **Mô hình Ollama**. Yêu cầu Ollama đi qua địa chỉ cục bộ `127.0.0.1:11434`.

Câu đề xuất tô vàng những từ được sửa hoặc thêm. Với từ thừa, phần cần bỏ được tô vàng và gạch ngang. Bạn có thể đối chiếu câu gốc ở **Xem ngữ cảnh**. Bấm **×** để bỏ một đề xuất sai. Đề xuất đó tiếp tục được ẩn khi rà lại cùng nội dung trong phiên ứng dụng đang mở.

## Mô hình chuyên sửa chính tả đáng thử

- **Nôm Small ONNX INT8** là lựa chọn ưu tiên nếu cần chạy CPU với gói khoảng 307 MB. Nôm công bố độ chính xác theo từ 77,30% trên bộ câu ngoài phân phối của họ. [Thông số và benchmark](https://huggingface.co/nrl-ai/vn-spell-correction-small-onnx-int8)
- **Nôm Small** có 115 triệu tham số, gói khoảng 530 MB. Bản gốc đạt 77,55% trên bộ 150 câu dùng để so trực tiếp với INT8. Tác giả khuyên dùng bản này khi có GPU và môi trường PyTorch. [So sánh hai phiên bản](https://huggingface.co/nrl-ai/vn-spell-correction-small-onnx-int8)
- **BARTpho-syllable-vi-spellcheck** được tác giả báo F1 phát hiện 91,0% và F1 sửa 85,7% trên VSEC với beam 4. Các chỉ số này đo khác với bộ Nôm. [Kết quả VSEC](https://huggingface.co/bravend/bartpho-syllable-vi-spellcheck)

Các số liệu công bố trên đây sử dụng những bộ kiểm thử khác nhau.

## Từ điển lỗi thường gặp và kiểm tra trình bày

Hai mục này nằm trong **Cài đặt**, mặc định bật và chạy cả khi chưa có mô hình.

- **Từ điển lỗi thường gặp**: đối chiếu các cặp từ hay viết sai. Cặp dễ nhầm chỉ chạy cùng mô hình chính tả và có thể mang nhãn "Chưa kiểm định ngữ cảnh".
- **Kiểm tra trình bày**: dấu câu, dấu cách và viết hoa đầu câu. Không áp dụng cho PDF. Từ 4 dấu cách liền nhau trở lên được xem là căn chỉnh cố ý.
