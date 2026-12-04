"""build_fork 常量与导入校验（完整构建需 root＋Linux＋qemu，在 CI 跑）。"""
import unittest

try:
    import build_fork
    import build
    HAVE = True
except Exception:
    HAVE = False


@unittest.skipUnless(HAVE, 'build_fork 导入需依赖')
class BuildForkTests(unittest.TestCase):
    def test_fork_naming(self):
        self.assertEqual(build_fork.IMAGE_PREFIX, 'microduck-wuxianguanghe')

    def test_upstream_key_matches_stock(self):
        # prepare 验签用的上游库存密钥须与上游 build.KEY 一致。
        self.assertEqual(build_fork.UPSTREAM_KEY, build.KEY)

    def test_reuses_upstream_base(self):
        self.assertEqual(build_fork.BASE, build.BASE)
        self.assertEqual(build_fork.PREP, build.PREP)


if __name__ == '__main__':
    unittest.main()
