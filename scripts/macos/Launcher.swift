import Cocoa

// A small native launcher; the project remains the single source of code/data.
final class Launcher: NSObject, NSApplicationDelegate {
    let site = URL(string: "http://127.0.0.1:8501/")!
    var server: Process?
    var output: FileHandle?

    func applicationDidFinishLaunching(_ notification: Notification) {
        DispatchQueue.global(qos: .userInitiated).async { self.launch() }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        return false // The initial launch is already checking/starting the service.
    }

    func fail(_ message: String) {
        DispatchQueue.main.async {
            NSApp.activate(ignoringOtherApps: true)
            let alert = NSAlert()
            alert.messageText = "Kairos 无法启动"
            alert.informativeText = message
            alert.alertStyle = .warning
            alert.addButton(withTitle: "好")
            alert.runModal()
            NSApp.terminate(nil)
        }
    }

    func command(_ executable: String, _ arguments: [String]) -> String {
        let task = Process(), pipe = Pipe()
        task.executableURL = URL(fileURLWithPath: executable)
        task.arguments = arguments
        task.standardOutput = pipe
        task.standardError = FileHandle.nullDevice
        do {
            try task.run()
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            task.waitUntilExit()
            return String(data: data, encoding: .utf8) ?? ""
        } catch { return "" }
    }

    func healthy() -> Bool {
        let done = DispatchSemaphore(value: 0)
        var ready = false
        var request = URLRequest(url: site.appendingPathComponent("_stcore/health"))
        request.timeoutInterval = 1
        request.cachePolicy = .reloadIgnoringLocalCacheData
        URLSession.shared.dataTask(with: request) { data, response, _ in
            ready = (response as? HTTPURLResponse)?.statusCode == 200 &&
                data.flatMap { String(data: $0, encoding: .utf8) } == "ok"
            done.signal()
        }.resume()
        done.wait()
        return ready
    }

    func launch() {
        guard let path = Bundle.main.object(forInfoDictionaryKey: "KairosProjectPath") as? String else {
            fail("启动应用缺少项目路径，请重新运行构建脚本。"); return
        }
        let project = URL(fileURLWithPath: path).standardizedFileURL
        let python = project.appendingPathComponent(".venv/bin/python")
        guard FileManager.default.fileExists(atPath: project.appendingPathComponent("app.py").path),
              FileManager.default.isExecutableFile(atPath: python.path) else {
            fail("找不到项目或 Python 环境：\n\(path)\n\n如果移动了项目，请重新构建 Kairos.app；首次使用请先运行 scripts/setup.sh。"); return
        }
        // Do not open or replace an unrelated service that happens to use 8501.
        let listeners = command("/usr/sbin/lsof", ["-nP", "-iTCP:8501", "-sTCP:LISTEN", "-Fp"])
            .split(separator: "\n").filter { $0.hasPrefix("p") }.map { String($0.dropFirst()) }
        for pid in Set(listeners) {
            let cwd = command("/usr/sbin/lsof", ["-a", "-p", pid, "-d", "cwd", "-Fn"])
                .split(separator: "\n").first { $0.hasPrefix("n") }.map { String($0.dropFirst()) }
            guard cwd == project.path else {
                fail("8501 端口已被其他程序占用。请先退出占用该端口的程序，再打开 Kairos。"); return
            }
        }
        if listeners.isEmpty {
            let log = project.appendingPathComponent("logs/launcher.log")
            do {
                try FileManager.default.createDirectory(at: log.deletingLastPathComponent(), withIntermediateDirectories: true)
                if !FileManager.default.fileExists(atPath: log.path) { FileManager.default.createFile(atPath: log.path, contents: nil) }
                output = try FileHandle(forWritingTo: log)
                output?.seekToEndOfFile()
                let process = Process()
                process.executableURL = python
                process.currentDirectoryURL = project
                process.arguments = ["-m", "streamlit", "run", project.appendingPathComponent("app.py").path,
                    "--server.address", "127.0.0.1", "--server.port", "8501", "--server.headless", "true"]
                process.standardInput = FileHandle.nullDevice
                process.standardOutput = output
                process.standardError = output
                try process.run()
                server = process
            } catch { fail("无法启动本地服务：\(error.localizedDescription)"); return }
        }
        for _ in 0..<60 {
            if let child = server, !child.isRunning {
                fail("服务启动后退出，请查看 \(path)/logs/launcher.log。"); return
            }
            if healthy() {
                DispatchQueue.main.async {
                    if NSWorkspace.shared.open(self.site) { NSApp.terminate(nil) }
                    else { self.fail("浏览器未能打开。请手动访问 http://127.0.0.1:8501/") }
                }
                return
            }
            Thread.sleep(forTimeInterval: 0.5)
        }
        // Only stop a process created by this launch, never an existing service.
        server?.terminate()
        fail("服务未能及时就绪，请查看 \(path)/logs/launcher.log 后重试。")
    }
}

let app = NSApplication.shared
let delegate = Launcher()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
