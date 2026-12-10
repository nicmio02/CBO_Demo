"""The agreements a user accepts at sign-up, and the version of each text.

The texts themselves live in frontend/src/i18n.js (keys "agreements.*"). Bump a
version here whenever its text changes there: everyone who accepted an older
version of a required agreement is asked again at their next login.
"""

AGREEMENT_VERSIONS = {
    # Sharing data with CBC, which stores, processes and analyses it and does not
    # share it with organisations outside the CBC; questions and requests about
    # one's data go to demo@example.com. Required to use the site.
    "data": "2026-12-08",
    # CBC may contact the user. Optional: GDPR consent must be freely given.
    "contact": "2026-10-30-draft",
}

REQUIRED_AGREEMENTS = ("data",)
