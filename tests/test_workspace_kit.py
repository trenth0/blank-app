"""UI-PRO presentation layer (workspace/ui/kit.py): wording, number formats, unchanged data and
disclosures that stay on the page. Headless; not a visual test."""
import unittest

try:                                      # the dashboard packages are optional for the engine
    import pandas as pd
    from streamlit.testing.v1 import AppTest

    from workspace.ui import kit
except ImportError:
    AppTest = kit = pd = None


@unittest.skipIf(kit is None, 'dashboard packages not installed')
class Wording(unittest.TestCase):
    def test_title_case_keeps_codes_numbers_and_names(self):
        for text, want in (
                ('operating forecast', 'Operating Forecast'),
                ('view risk comparison', 'View Risk Comparison'),
                ('share of the loan', 'Share of the Loan'),
                ('lender irr after pik', 'Lender IRR After PIK'),
                ('1. credit risk', '1. Credit Risk'),
                ('run `abc_1` now', 'Run `abc_1` Now'),
                ('EBITDA (USD m)', 'EBITDA (USD m)')):
            self.assertEqual(kit.title_case(text), want)

    def test_field_names_and_codes_read_as_words(self):
        self.assertEqual(kit.label('interest_coverage'), 'Interest Coverage')
        self.assertEqual(kit.words('payment_default'), 'Payment Default')
        self.assertEqual(kit.words(True), 'Yes')
        self.assertEqual(kit.words(3.5), 3.5)
        self.assertEqual(kit.option(12), '12')                     # Streamlit needs text


@unittest.skipIf(kit is None, 'dashboard packages not installed')
class Numbers(unittest.TestCase):
    def test_formats(self):
        for name, values, x, want in (
                ('debt', [1234.56789], 1234.56789, '1,234.57'),
                ('gross_leverage', [7.0149], 7.0149, '7.01x'),
                ('default_rate', [0.09421], 0.09421, '9.42%'),
                ('lgd', [0.51234], 0.51234, '51.2%'),
                ('accrued_pik', [0.5], 0.5, '0.50'),               # money, not a percentage
                ('paths', [2000.0], 2000.0, '2,000'),
                ('year', [2031], 2031, '2031'),
                ('fee', [0.0123], 0.0123, '0.0123')):              # a small amount stays readable
            self.assertEqual(kit.formatter(name, values).format(x), want, name)

    def test_no_displayed_number_has_five_decimals(self):
        for name in ('debt', 'expected_loss', 'cash', 'multiple', 'irr', 'spread', 'recovery'):
            for x in (0.1234567, 12.3456789, 98765.4321):
                shown = kit.formatter(name, [x]).format(x)
                self.assertLessEqual(len(shown.rstrip('%x').partition('.')[2]), 4, (name, shown))

    def test_sentence_shortens_ledger_text_only(self):
        self.assertIn('12.35', kit.sentence('paid 12.3457'))


@unittest.skipIf(kit is None, 'dashboard packages not installed')
class Tables(unittest.TestCase):
    def test_the_data_behind_a_table_is_unchanged(self):
        class Capture:
            def dataframe(self, data, **kw):
                self.data, self.kw = data, kw
        df = pd.DataFrame(dict(facility=['first_lien_tl'], debt=[12.3456789], empty=[None]))
        before, at = df.copy(deep=True), Capture()
        kit.table(df, at=at)
        pd.testing.assert_frame_equal(df, before)
        pd.testing.assert_frame_equal(at.data.data, before)         # the Styler's own data
        self.assertEqual(at.kw['column_config']['debt'], 'Debt')
        self.assertIsNone(at.kw['column_config']['empty'])           # an empty column is hidden


def _page():
    from workspace.ui import kit as st
    st.header('risk comparison')
    st.disclosure('Full wording of the mandatory disclosure.')
    st.subheader('expected loss')
    st.caption('Short note.')
    st.caption('A long explanation of the method. ' * 6)
    st.caption('A second long explanation of the method. ' * 6)
    st.markdown('**Key difference:** not available - the backend refused the paired comparison, '
                'so the standalone values above are not a paired result.')


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class Pages(unittest.TestCase):
    def test_notes_and_disclosures_stay_on_the_page(self):
        at = AppTest.from_function(_page).run()
        self.assertFalse(at.exception)
        self.assertEqual(at.header[0].value, 'Risk Comparison')
        self.assertEqual([e.label for e in at.expander].count('Notes'), 1)   # one panel, two notes
        text = ' '.join(c.value for c in at.caption)
        self.assertIn('A long explanation', text)
        self.assertIn('A second long explanation', text)
        self.assertIn('Full wording of the mandatory disclosure.', at.warning[0].value)
        # an "unavailable" statement is a result, not an explanation: always visible
        self.assertTrue(any('not available - the backend refused' in m.value for m in at.markdown))


if __name__ == '__main__':
    unittest.main()
