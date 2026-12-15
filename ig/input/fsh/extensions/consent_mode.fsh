Extension: ConsentMode
Id: consent-mode
Title: "Modalité de consentement"
Description: "Modalité de consentement éclairé du patient (OPT_IN, OPT_OUT, EMERGENCY_OVERRIDE)."
* ^url = "http://interop-sante.gouv.tg/fhir/StructureDefinition/consent-mode"
* ^status = #active
* ^context[+].type = #element
* ^context[=].expression = "Patient"
* ^context[+].type = #element
* ^context[=].expression = "Encounter"
* value[x] only code or string
* valueCode from TogoConsentModeVS (extensible)
