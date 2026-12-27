"""采集自有进程及后代，兼容 Windows 虚拟环境启动器与实际解释器分离。"""


class ProcessTreeSampler:
    def __init__(self, root, gone_errors=(ProcessLookupError,)):
        self.root = root
        self.gone_errors = gone_errors
        self.known = {}

    def sample(self):
        """保留进程对象以计算相邻采样 CPU；不把启动器的内存当作服务内存。"""
        result = {'cpu_percent': 0.0, 'rss_mb': 0.0, 'threads': 0, 'pids': [], 'unavailable_pids': [], 'process_count': 0}
        try:
            candidates = [self.root, *self.root.children(recursive=True)]
        except self.gone_errors:
            return {**result, 'unavailable_pids': [self.root.pid]}
        alive = set()
        for candidate in candidates:
            try:
                key = (candidate.pid, candidate.create_time())
                if key in alive:
                    continue
                alive.add(key)
                process = self.known.setdefault(key, candidate)
                cpu = process.cpu_percent()
                rss = process.memory_info().rss / 1024**2
                threads = process.num_threads()
                result['cpu_percent'] += cpu
                result['rss_mb'] += rss
                result['threads'] += threads
                result['pids'].append(process.pid)
            except self.gone_errors:
                result['unavailable_pids'].append(candidate.pid)
        self.known = {key: value for key, value in self.known.items() if key in alive}
        result['process_count'] = len(result['pids'])
        return result
