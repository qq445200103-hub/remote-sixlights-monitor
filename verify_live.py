"""Read-only live acceptance probe. Prints event types, never credentials or model output."""
import sys
import threading
from bridge import Bridge

PROMPT = '请只回复：小茶灵六灯测试通过'
EXPECTED = '小茶灵六灯测试通过'


class LiveProbe(Bridge):
    def __init__(self):
        super().__init__()
        self.finished = threading.Event()
        self.terminal = None

    def _handle(self, message):
        super()._handle(message)
        params = message.get('params') or {}
        method = message.get('method')
        if method == 'turn/started':
            print('收到 turn/started · 执行', flush=True)
        elif method == 'turn/completed':
            self.terminal = (params.get('turn') or {}).get('status')
            print('收到 turn/completed ·', self.terminal, flush=True)
            self.finished.set()
        elif method in ('item/commandExecution/requestApproval','item/fileChange/requestApproval','item/permissions/requestApproval'):
            print('收到真实审批请求。自检不发送批准决定。', flush=True)
            self.finished.set()

    def _disconnect(self, why):
        super()._disconnect(why)
        self.finished.set()


def main():
    bridge = LiveProbe()
    try:
        bridge.start()
        if not bridge.ready:
            print('握手失败。', bridge.error)
            return 1
        print('真实 App Server 已握手。')
        bridge.create(0)
        print('thread/start 初始状态 ·',bridge.snapshot()['slots'][0]['status'],flush=True)
        bridge.send_text(0, PROMPT)
        if not bridge.finished.wait(120):
            print('等待结束事件超时。')
            return 2
        slot = bridge.snapshot()['slots'][0]
        success = bridge.terminal == 'completed' and slot['message'].strip() == EXPECTED
        print('指定回复完全匹配。' if success else '指定回复尚未验证。')
        return 0 if success else 2
    except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
        print('自检失败 ·', type(exc).__name__)
        return 1
    finally:
        bridge.close()

if __name__ == '__main__':
    sys.exit(main())
