"""WorldForge desktop entry point."""
import sys

if sys.version_info < (3, 12):
    raise SystemExit("WorldForge requires Python 3.12 or newer.")

def run():
    from worldforge import runtime
    worker = sys.argv[1:2]==['--export-worker']
    try:
        runtime.configure(worker)
        runtime.check_data()
        if worker:
            from worldforge.export_worker import frozen_main
            return frozen_main(sys.argv[2:])
        from worldforge.app import main
        return main()
    except Exception as error:
        import logging
        logging.exception('WorldForge')
        if runtime.FROZEN and not worker and '--smoke-test' not in sys.argv:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,f'启动失败。{error}\\n{runtime.FIX}','WorldForge',16)
        return 1


if __name__ == "__main__":
    raise SystemExit(run())
