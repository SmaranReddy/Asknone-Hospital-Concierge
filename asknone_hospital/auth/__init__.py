"""Patient authentication: mobile-number OTP sign-in, identity resolution, delegations and server-side sessions.

Pieces (see PATIENT_AUTHENTICATION.md):
  phone.py      E.164 normalisation.
  settings.py   ASKNONE_ENV / ASKNONE_OTP_MODE / ASKNONE_APP_SURFACE / secrets, and the startup guard.
  otp.py        OTP providers: a development provider (fabricated numbers only) and the provider contract for an approved SMS
                gateway, which fails closed while no adapter is installed.
  identity.py   PatientIdentityResolver: which patient (or delegated attendant) a verified number belongs to.
  delegations.py  Verified attendant delegations (permissions, expiry, revocation, audit).
  service.py    PatientAuth: OTP challenges, verification, sessions, logout.
  scope.py      PatientScope: the only object the patient UI is given. Every call re-validates the session and is limited to the
                signed-in patient's own records.

Proving control of a mobile number does not by itself prove which patient someone is: the resolver decides that, from a source
the hospital controls. Nothing here trusts a patient ID supplied by the browser, a URL or a model.
"""
