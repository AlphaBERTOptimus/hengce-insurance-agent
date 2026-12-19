"""留资联系方式：手机/微信/邮箱至少一个，偏好渠道，后台可见，旧 contact 兼容。"""
import tempfile
import unittest
from pathlib import Path

from hengce_core.gap_contact import validate_contacts, validate_message
from tests.captcha_helper import stamp
from tests.test_book_mail import Client, start_site

ROOT = Path(__file__).resolve().parent.parent


def email_problem(email):
    return None if "@" in email and "." in email.split("@")[1] else "bad"


class ValidateContacts(unittest.TestCase):
    def test_at_least_one_and_formats(self):
        self.assertIn("至少留一个", validate_contacts({}, email_problem)[1])
        self.assertIn("11 位", validate_contacts({"phone": "12345"}, email_problem)[1])
        self.assertIn("微信号", validate_contacts({"wechat": "1abc"}, email_problem)[1])
        self.assertIn("邮箱", validate_contacts({"email": "nope"}, email_problem)[1])

    def test_each_channel_alone_and_preferred_fallback(self):
        for data, channel in (({"phone": "+86 136-0000-0000"}, "phone"),
                              ({"wechat": "flora_huang"}, "wechat"),
                              ({"email": "A@Example.com"}, "email")):
            fields, problem = validate_contacts(data, email_problem)
            self.assertIsNone(problem, data)
            self.assertEqual(fields["preferred"], channel)
        fields, _ = validate_contacts({"wechat": "flora_huang", "preferred": "phone"}, email_problem)
        self.assertEqual(fields["preferred"], "wechat")

    def test_legacy_contact_and_phone_wechat_single_column(self):
        fields, _ = validate_contacts({"contact": "13600000000"}, email_problem)
        self.assertEqual(fields["phone"], "13600000000")
        fields, _ = validate_contacts({"phone": "flora_huang"}, email_problem)
        self.assertEqual(fields["wechat"], "flora_huang")

    def test_message_without_email(self):
        fields, problem = validate_message(
            {"consent": True, "wechat": "flora_huang", "body": "想试用"}, email_problem)
        self.assertIsNone(problem)
        self.assertEqual(fields["email"], "")

    def test_copy_phone_wechat_first(self):
        contact_js = (ROOT / "web/gap-contact.js").read_text(encoding="utf-8")
        self.assertLess(contact_js.index('name="phone"'), contact_js.index('name="email"'))
        self.assertIn("至少填一个", contact_js)
        self.assertNotIn("同一邮箱", contact_js)
        library = (ROOT / "web/library.html").read_text(encoding="utf-8")
        self.assertIn('id="f-wechat"', library)
        self.assertIn("至少填一个", library)
        privacy = (ROOT / "web/privacy.html").read_text(encoding="utf-8")
        self.assertIn("手机号、微信号", privacy)
        self.assertIn("不用于登录", privacy)


class LeadFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="hengce-lead-"))
        cls.proc, cls.base = start_site(cls.tmp)
        cls.admin = Client(cls.base)
        code, d = cls.admin.call("/api/register", stamp(cls.base, {
            "email": "admin@test.local", "password": "Test-admin-123", "consent": True,
            "phone": "13600000000", "wechat": "admin_wx"}))
        assert code == 200, d

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)

    def test_book_message_apply_admin_visible(self):
        anon = Client(self.base)
        code, d = anon.call("/api/book", stamp(self.base, {
            "name": "甲", "topics": ["条款出处核对"], "note": ""}))
        self.assertEqual(code, 400)
        self.assertIn("至少留一个", d["message"])
        code, d = anon.call("/api/book", stamp(self.base, {
            "name": "甲", "wechat": "jia_wx01", "preferred": "wechat",
            "topics": ["条款出处核对"], "note": "试点"}))
        self.assertEqual(code, 200, d)
        code, d = anon.call("/api/gap/message", stamp(self.base, {
            "name": "乙", "phone": "13700000000", "body": "想沟通试用", "consent": True}))
        self.assertEqual(code, 200, d)
        code, d = self.admin.call("/api/pro-apply", {
            "plan": "pro", "period": "year", "phone": "13800000000", "preferred": "phone"})
        self.assertEqual(code, 200, d)
        _, inbox = self.admin.call("/api/admin/inbox")
        book = [b for b in inbox["bookings"] if b["wechat"] == "jia_wx01"][0]
        self.assertEqual(book["preferred"], "wechat")
        app = inbox["applications"][0]
        self.assertEqual(app["phone"], "13800000000")
        self.assertEqual(app["preferred"], "phone")
        _, msgs = self.admin.call("/api/admin/gap-messages")
        msg = [m for m in msgs["messages"] if m["phone"] == "13700000000"][0]
        self.assertEqual(msg["email"], "")
        self.assertEqual(msg["preferred"], "phone")


if __name__ == "__main__":
    unittest.main()
