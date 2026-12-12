# 当前实现架构

Tk 桌面入口 app.py。capture.py 在工作线程发布摄像头帧。comparison.py 提供等比归一化和叠图。library.py 按帖本和原始目标字检索参考。
engine.py 在分析线程执行质量、对比、证据哈希、发送本机 VLM、结构校验及归档。attempt.py 记录状态及事件，report_contract.py 校验点评。history.py 查询旧版及当前报告。
独立 Ollama 服务由 PowerShell 启动，只绑定 127.0.0.1:11435。未实现的架构与差距见实施计划和验收记录。
