# Rà soát tiếng Việt — bản nâng cấp V6

**Nền áp dụng:** V1 + V2 + V3 + V4 + V5 đã tích hợp theo đúng thứ tự. Bản ZIP V6 chỉ gồm những file thay đổi hoặc mới. Sao lưu thư mục ứng dụng trước khi chép đè. Đóng ứng dụng và các worker đang chạy. Không xóa từ điển SQLite, model, thư viện hiện có hoặc UI. Không cần tải thư viện mới cho các module V6. Không thay đổi Word COM V4.

## 1. Cấu trúc file

### Thay thế
- `engine.py`: giữ API cũ, cải tiến phân đoạn và bảo vệ request Ollama; tái xuất `Scanner` từ module mới.
- `engine_edits.py`: thêm trường bằng chứng cho `Edit`, cho phép trì hoãn mở rộng anchor đến tầng toàn đoạn; giữ tọa độ khi câu bắt đầu bằng khoảng trắng.
- `grammar_checks.py`: nâng phiên bản policy, bổ sung mẫu lỗi rõ ràng, bảo vệ từ láy/lặp tu từ.
- `grammar_review.py`: xác nhận theo toàn đoạn hoặc cửa sổ câu hoàn chỉnh; phân biệt xác nhận thật và fallback; chia lô theo độ dài.
- `session.py`: worker bố cục riêng, trạng thái bố cục, polling thích ứng.
- `session_ai.py`: ưu tiên đoạn thay đổi, không giữ lỗi ngôn ngữ khi đoạn gốc đổi, công bố kết quả AI không chờ bố cục, hợp nhất và loại đề xuất xung đột.
- `issue_rows.py`: đưa mức bằng chứng vào lý do hiển thị (Xem ngữ cảnh), thêm evidence/confidence_rank.
- `spelling.py`: thời gian giữ model cấu hình được, thống kê input/output vượt giới hạn và thiết bị thực tế.
- `spelling_worker.py`: số luồng CPU cấu hình được, CUDA tùy chọn với fallback CPU, microbatch theo tokenizer, không dùng kết quả cửa sổ lỗi.

### Bổ sung
- `scanner.py`: cache ứng viên/đánh giá ngữ nghĩa riêng, xác minh từng lần xuất hiện, giữ kết quả theo thứ tự nguồn, tiền nạp lô kế tiếp.
- `vietnamese_words.py`, `vietnamese_lexicon.txt`: từ điển cụm tiếng Việt, longest-match có offset; không thay đổi text gốc hoặc tokenizer của AI. Chỉ là seed từ điển, không phải bộ tách từ học máy tổng quát. Có thể bổ sung từ ghép/thuật ngữ đã kiểm chứng, mỗi dòng một cụm 2–6 tiếng, khởi động lại ứng dụng. Không thêm cụm tùy tiện vì có thể chặn lỗi hợp lệ.
- `language_quality.py`: kiểm định theo toàn đoạn, bảo vệ cụm đúng, thu gọn anchor dài bằng đơn vị từ vựng, mẫu lỗi xác định, định danh phép sửa tối thiểu, phát hiện xung đột và cửa sổ kiểm định.
- `scan_pipeline.py`: batch giới hạn, producer-consumer tiền nạp một lô, bộ đếm/thời gian.
- `layout_pipeline.py`: một consumer bố cục, gộp yêu cầu và bỏ kết quả lỗi thời.
- `model_batching.py`: chia cửa sổ theo tokenizer, nhóm đầu vào cùng độ dài, giữ đúng thứ tự, bảo toàn toàn câu nếu một cửa sổ thất bại.
- `runtime_options.py`: cấu hình tài nguyên qua biến môi trường, giá trị có giới hạn.
- `quality_metrics.py`, `evaluate_quality.py`, `benchmark_pipeline.py`: đo chất lượng và mô phỏng chồng lấp công việc.
- `benchmarks/vi_seed.jsonl`: 48 ca tổng hợp tự xây dựng (24 có lỗi, 24 đúng); các ca được gán nhãn thủ công, chưa phải benchmark đại diện đã được thẩm định độc lập. Các file JSON kết quả là kết quả chạy trong môi trường phát triển.
- `tests/test_v6_quality_performance.py`: 30 test bổ sung. Giữ nguyên 79 test trước.

## 2. Quy trình mới

**Phát hiện:** snapshot -> tách đoạn/câu theo từ vựng -> truy cache ứng viên -> AI Seq2Seq/Ollama và quy tắc -> kiểm tra offset trên paragraph gốc -> kiểm tra ngôn ngữ -> kiểm định ngữ nghĩa -> gom đề xuất không xung đột -> hiển thị. Bản V6 dùng mục tiêu 320, giới hạn 720 ký tự cho segment, ưu tiên cuối câu. Đây không phải giới hạn token của model; `model_batching` tiếp tục kiểm tra chính xác theo tokenizer. Với đoạn cực dài không có ranh giới an toàn, vẫn có thể bỏ sót lỗi.

**Định vị:** kết quả UI có thể xuất hiện trước trang/dòng. `LayoutWorker` tính trang/dòng sau đó; vẫn dùng Word COM STA duy nhất của V4 và Range.Select(), không thay đổi định dạng. Trong chế độ nạp file, đợi cả hai nhánh AI kết thúc rồi lấy bố cục; chế độ theo dõi Word lấy theo lô. Kiểm tra cancel và snapshot trước khi công bố. Các yêu cầu bố cục đã thử mà thất bại được đánh dấu trong snapshot để không lặp vô hạn, có thể rà lại để thử lần nữa. Không bổ sung Word Story mới.

**Cache:** cache câu (1200), cache ứng viên (3000), cache kiểm định chính tả và ngữ pháp (mỗi loại 3000). Khóa chứa model/tác vụ/chính sách/đoạn gốc và ngữ cảnh khi phù hợp. Cache ngữ pháp được sử dụng lại qua các snapshot thay đổi của cùng tài liệu khi paragraph và phép sửa giống hệt; rà lại snapshot không đổi vẫn kiểm định ngữ pháp. Cache chính tả sử dụng lại kết luận semantic hợp lệ của cùng model/paragraph/phép sửa. Không cache kết luận fallback như semantic. Không cache kết quả Seq2Seq bị giới hạn token. Các cache trong RAM, không ghi văn bản ra log. Khi thay model weights nhưng giữ nguyên tên hoặc sửa từ điển từ vựng, khởi động lại ứng dụng để tránh cache cũ. Không phải hệ thống chỉ đọc phần Word thay đổi: watcher vẫn đọc snapshot, phần suy luận và kiểm định được tái sử dụng theo nội dung.

**Độ tin cậy:** confidence_rank = 4 (LLM xác nhận trên toàn đoạn), 3 (LLM xác nhận trên cửa sổ câu), 2 (quy tắc xác định), 1 (kiểm tra cấu trúc), 0 (chưa kiểm định ngữ cảnh). Đây là phân hạng bằng chứng, không phải xác suất đúng và không được hiệu chỉnh thống kê. Có thể bật strict spelling để ẩn đề xuất chính tả chưa được kiểm định ngữ cảnh. Lỗi ngữ pháp vẫn dùng fallback bảo thủ khi không có LLM. Các lỗi có phép sửa xung đột bị loại thay vì chọn tùy tiện.

**Song song:** hai nhánh AI hiện hữu; mỗi nhánh local CPU có thể tiền nạp một lô tiếp theo khi coordinator đang xử lý lô trước; không chạy hai inference đồng thời trên cùng LocalCorrector. LayoutWorker độc lập, mọi COM vẫn qua STA. Mặc định serialize `/api/generate` của Ollama để tránh tranh VRAM. Có thể cấu hình song song 2 request nếu server và tài nguyên thực sự hỗ trợ. Khi bật CUDA cho local worker, tắt prefetch local một cách bảo thủ; hai nhánh model riêng vẫn có thể cùng sử dụng tài nguyên. Không bảo đảm Ollama và PyTorch tự phân chia VRAM tối ưu. Thời gian giảm thực tế phụ thuộc phần cứng/model. COM và HTTP đang chạy không bị cưỡng chế ngắt bởi cancel; kết quả cũ bị bỏ.

## 3. Cài đặt, kiểm tra

Giải nén ZIP V6 vào thư mục gốc đang chạy V5. Kiểm tra:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node .\tests\test_ui_navigation.cjs
.\.venv\Scripts\python.exe app.py
```

Không chạy `compileall -q .` vì sẽ quét `.venv`, `models` và thư viện. Có thể kiểm tra file Python gốc bằng PowerShell:

```powershell
Get-ChildItem -File -Filter *.py | ForEach-Object { .\.venv\Scripts\python.exe -m py_compile $_.FullName }
.\.venv\Scripts\python.exe -m compileall -q tests
```

Nếu đóng gói EXE, cần build lại và bổ sung các file Python mới và `vietnamese_lexicon.txt` vào data/runtime theo cấu trúc bản đóng gói đang dùng. `spelling_worker.py` cần truy cập `runtime_options.py`, `model_batching.py`, `vietnamese_words.py` ở thư mục script; đảm bảo các file này được phân phối kèm worker. Chưa có file spec/inno setup hiện tại để cập nhật trực tiếp.

## 4. Cấu hình tài nguyên (PowerShell, trước khi mở app)

| Biến | Mặc định | Giới hạn / ý nghĩa |
|---|---|---|
| RSV_DEVICE | cpu | cpu/cuda/auto; cuda/auto thử CUDA với model PyTorch nếu sẵn có, Nôm vẫn CPU |
| RSV_CPU_THREADS | min(4, max(1, logical cores // 2)) | 1–32 mỗi worker; tránh quá nhiều luồng khi hai model chạy |
| RSV_LOCAL_BATCH | 2 | 1–8, số segment mỗi lô local và tối đa mẫu/microbatch |
| RSV_TOKEN_BUDGET | 1024 | 128–4096, ngân sách token input có padding cho microbatch; một mẫu đơn lớn vẫn xử lý nếu trong giới hạn model |
| RSV_PREFETCH | 1 | 0 tắt tiền nạp, 1 bật khi local CPU |
| RSV_IDLE_SECONDS | 45 | 5–600, thời gian model rảnh trước giải phóng |
| RSV_OLLAMA_PARALLEL | 1 | 1–2 yêu cầu generate đồng thời ở client; không thay cấu hình server |
| RSV_STRICT_SPELL | 0 | 1 ẩn đề xuất chính tả chưa xác minh ngữ cảnh |

Máy văn phòng không GPU hoặc VRAM thấp, nên bắt đầu:

```powershell
$env:RSV_DEVICE='cpu'
$env:RSV_CPU_THREADS='2'
$env:RSV_LOCAL_BATCH='2'
$env:RSV_TOKEN_BUDGET='1024'
$env:RSV_PREFETCH='1'
$env:RSV_OLLAMA_PARALLEL='1'
$env:RSV_IDLE_SECONDS='90'
$env:RSV_STRICT_SPELL='1'
.\.venv\Scripts\python.exe app.py
```

Đối với máy có NVIDIA CUDA tương thích và đủ VRAM, thử riêng:

```powershell
$env:RSV_DEVICE='cuda'
$env:RSV_LOCAL_BATCH='1'
$env:RSV_TOKEN_BUDGET='512'
.\.venv\Scripts\python.exe app.py
```

Giá trị cấu hình được đọc khi chương trình/worker chạy; nên thoát app rồi mở lại khi đổi. `RSV_DEVICE` không điều khiển thiết bị của Ollama. CUDA OOM trong lúc sinh được thử lại bằng CPU. Lỗi không phải OOM được báo chứ không che giấu. Không bảo đảm tất cả bản torch/ONNX trên Windows tương thích; cần kiểm nghiệm tại máy. Giữ model lâu hơn sẽ tốn RAM/VRAM.

## 5. Đo chất lượng và tốc độ

```powershell
.\.venv\Scripts\python.exe evaluate_quality.py --mode rules --output rules.json
.\.venv\Scripts\python.exe evaluate_quality.py --mode ollama --model qwen3.5:4b --output ollama.json
.\.venv\Scripts\python.exe evaluate_quality.py --mode local --model bartpho --reviewer qwen3.5:4b --output bartpho.json
.\.venv\Scripts\python.exe evaluate_quality.py --mode local --model vit5 --output vit5.json
.\.venv\Scripts\python.exe benchmark_pipeline.py
```

`--mode local` sử dụng tiến trình worker Windows như app. Với `--model vit5`, reviewer có thể khai báo bằng `--reviewer` trong công cụ đánh giá; cấu hình ViT5 độc lập của app vẫn không bắt buộc Ollama. Đánh giá exact edit effect, không so sánh cứng độ dài anchor. Tập seed có 10 lỗi chính tả, 7 thiếu từ, 7 thừa từ, 24 câu đúng. Chỉ số `null` là không xác định mẫu số, không tự coi là 100%. Kết quả rule-only có 12 TP, 0 FP, 12 FN, Precision 100%, Recall 50%, F1 66.67% trên tập nhỏ này; quy tắc không rà chính tả. Tập seed chứa các mẫu được phát triển cùng bộ quy tắc, không độc lập; không dùng các số này để khẳng định độ chính xác AI thực tế. Cần xây tập holdout gán nhãn thủ công, không dùng để thiết kế rule, để đánh giá khách quan. Chạy thêm tài liệu thật của đơn vị tại máy offline.

Pipeline mô phỏng: 24 lô, detect chờ 20 ms, review chờ 15 ms, trung vị 3 lượt. Xem `benchmarks/pipeline_result.json`. Không phải benchmark inference/COM, không chứng minh giảm thời gian thực tế.

Theo dõi log:

```powershell
Get-Content .\logs\proofreading.log -Tail 50 -Wait
Get-Content .\logs\word_navigation.log -Tail 50 -Wait
```

`SCAN_METRICS`: tổng segment duy nhất, cache hit, số kiểm định mới/tái sử dụng, thời gian detection/review/wall (có thể chồng lấp nhau). `LAYOUT_METRICS`: số yêu cầu bố cục và số Range lấy được. `MODEL_DEVICE`: thiết bị thực tế của worker. `MODEL_TOKEN_LIMIT`: số mẫu/cửa sổ bỏ qua. Không ghi nội dung văn bản vào log mới. Để đo V5/V6 công bằng: cùng tài liệu/model, cấu hình, số lần chạy, tách cold/warm cache, khởi động lại app giữa các lần đo cold; đối chiếu cả chất lượng và thời gian. Kết quả thực tế phải đo trên máy đích.

## 6. Phạm vi kiểm thử và giới hạn

- 109/109 unittest Python (79 cũ + 30 mới), 8/8 test JS eligibility, trên Python 3.13.5 Linux. Model và Word COM được giả lập trong test; chưa chạy Windows/Word thật, trọng số AI thật hay CUDA thật. Không tuyên bố đã đạt tốc độ/độ chính xác thực nghiệm trên máy người dùng.
- Bộ tách từ dựa vào từ điển longest-match, không phải parser hoặc mô hình phân đoạn tiếng Việt được huấn luyện. Chưa xử lý đầy đủ đa nghĩa hoặc danh từ riêng. Ngữ pháp vẫn chủ yếu ba nhóm lỗi; không thêm cơ chế sửa tự động thứ tự từ hay viết lại câu, tránh thay đổi nghĩa văn bản hành chính. Đề xuất cấu trúc phức tạp không biểu diễn được bằng phép thêm/xóa sẽ bị bỏ qua.
- Câu dài không có ranh giới đáng tin hoặc quá ngân sách model vẫn có thể bị bỏ qua. Cửa sổ kiểm định tối đa 1800 ký tự với câu hoàn chỉnh nếu chọn được; thiếu ngữ cảnh xa có thể ảnh hưởng đánh giá. Lỗi xung đột bị loại, có thể giảm Recall.
- Confidence rank là bằng chứng, chưa được calibration. Cần bộ dữ liệu chuẩn độc lập để hiệu chỉnh xác suất. Cache theo tên model, không hash trọng số. Không ghi nội dung benchmark riêng của người dùng vào log, file JSON đánh giá lưu ID và số đếm.
- Không thay đổi cơ chế Range.Select/Word COM V4, chưa thêm timeout/watchdog cưỡng chế COM, chưa tối ưu Rust, chưa mở rộng Word Story. Layout bất đồng bộ có thể làm trang/dòng xuất hiện muộn hơn lỗi. Các mục không lấy được bố cục sẽ tiếp tục hiển thị dấu — như V5, không bịa số.
- Không sửa file UI và cấu hình JSON cũ. Phân hạng bằng chứng được hiển thị trong Xem ngữ cảnh thông qua reason. Khi xuất EXE cần kiểm tra spec/installer và các module đi kèm.
