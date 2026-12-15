Profile: TogoEncounter
Parent: Encounter
Id: togo-encounter
Title: "Profil TogoEncounter - Consultation et Séjour Hospitalier"
Description: "Profil national pour les consultations externes, urgences et hospitalisations au Togo."
* ^url = "http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-encounter"
* ^status = #active

* identifier 0..* MS
* status 1..1 MS
* class 1..1 MS
* subject 1..1 MS
* subject only Reference(TogoPatient)
* serviceProvider 0..1 MS
* serviceProvider only Reference(TogoOrganization)
* location 0..* MS
* location.location only Reference(TogoLocation)
* period 0..1 MS
* period.start 0..1 MS
* period.end 0..1 MS
* diagnosis 0..* MS
* diagnosis.condition only Reference(TogoCondition)
* reasonCode 0..* MS
* extension contains ConsentMode named consentMode 0..1 MS
