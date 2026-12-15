Profile: TogoImmunization
Parent: Immunization
Id: togo-immunization
Title: "Profil Togo Immunization (Vaccination PEV)"
Description: "Profil national pour l'administration vaccinale selon le calendrier officiel du Programme Élargi de Vaccination (PEV) du Togo."
* ^url = "http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-immunization"
* ^status = #active
* status 1..1 MS
* vaccineCode 1..1 MS
* vaccineCode from $TG_VS_PEV (extensible)
* patient 1..1 MS
* patient only Reference(TogoPatient)
* encounter 0..1 MS
* encounter only Reference(TogoEncounter)
* occurrence[x] 1..1 MS
* occurrence[x] only dateTime
* occurrenceDateTime 1..1 MS
* lotNumber 0..1 MS
* location 0..1 MS
* location only Reference(TogoLocation)
* protocolApplied MS
* protocolApplied obeys inv-imm-dose
* protocolApplied.doseNumberPositiveInt 1..1 MS

Invariant: inv-imm-dose
Description: "Le numéro de dose doit être compris entre 1 et 5 selon le calendrier vaccinal PEV Togo."
Severity: #error
Expression: "doseNumberPositiveInt.empty() or (doseNumberPositiveInt >= 1 and doseNumberPositiveInt <= 5)"
