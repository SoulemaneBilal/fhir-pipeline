Profile: TogoMedicationRequest
Parent: MedicationRequest
Id: togo-medication-request
Title: "Profil Togo MedicationRequest (Prescription Thérapeutique)"
Description: "Profil national pour les prescriptions de médicaments essentiels au Togo selon la nomenclature ATC de l'OMS."
* ^url = "http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-medication-request"
* ^status = #active
* status 1..1 MS
* intent 1..1 MS
* medication[x] 1..1 MS
* medicationCodeableConcept from $TG_VS_MED (extensible)
* subject 1..1 MS
* subject only Reference(TogoPatient)
* encounter 0..1 MS
* encounter only Reference(TogoEncounter)
* authoredOn MS
* dosageInstruction MS
* dosageInstruction.text MS
