"""The load profiles bar (serve/web/loader.js): Use puts the profile's name in the name field, so Save as profile writes over it, and a pencil beside
Use lets the name be changed. The page is read, not run."""
import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
JS = (WEB / "loader.js").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")
CSS = (WEB / "app.css").read_text(encoding="utf-8")


class ProfileEditPageTest(unittest.TestCase):
    def test_use_fills_the_name_field_with_the_profile_unless_it_is_built_in(self):
        self.assertIn('input.value = prof.builtin ? "" : name', JS)

    def test_the_name_typed_survives_a_redraw_of_the_bar(self):
        self.assertIn("typedBefore", JS)
        self.assertIn('box.querySelector("[data-pf-name]").value = typedBefore', JS)

    def test_a_pencil_beside_use_edits_the_name_and_enter_renames(self):
        self.assertRegex(JS, r'data-pf="edit"[^>]*aria-label=')
        self.assertIn('act === "edit"', JS)
        self.assertIn('dataset.mode = "rename"', JS)
        self.assertIn('e.target.dataset.mode === "rename" ? "rename" : "save"', JS)
        self.assertIn("disabled = !editable || !p || !!p.builtin", JS)             # a built-in profile has no name to change

    def test_the_new_strings_are_in_both_languages(self):
        it_start = I18N.index('"ld.profile.rename": "Rinomina"')
        en, it = I18N[:it_start], I18N[it_start - 300:]
        for key in ("ld.profile.edit", "ld.profile.editing"):
            self.assertIn(f'"{key}":', en, key)
            self.assertIn(f'"{key}":', it, key)

    def test_the_pencil_is_a_44_px_target(self):
        self.assertRegex(CSS, r"\.pf-edit \{[^}]*min-width: 44px")


if __name__ == "__main__":
    unittest.main()
