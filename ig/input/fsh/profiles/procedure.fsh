Profile: TogoProcedure
Parent: Procedure
Id: togo-procedure
Title: "Profil Togo Procedure (Actes et Chirurgies Obstétricales)"
Description: "Profil national pour les actes médico-chirurgicaux et chirurgies obstétricales (césariennes, accouchements) au Togo, avec gouvernance de l'invariant biologique INV-02."
* ^url = "http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-procedure"
* ^status = #active
* obeys inv-02
* status 1..1 MS
* code 1..1 MS
* code from $TG_VS_PROC (extensible)
* subject 1..1 MS
* subject only Reference(TogoPatient)
* encounter 0..1 MS
* encounter only Reference(TogoEncounter)
* performed[x] 0..1 MS
* performedDateTime MS
* performer MS
* performer.actor MS
* performer.actor only Reference(Practitioner or PractitionerRole or TogoOrganization)
* location 0..1 MS
* location only Reference(TogoLocation)

Invariant: inv-02
Description: "Les actes obstétricaux et de santé maternelle (césarienne, accouchement) sont strictement réservés aux patientes de sexe féminin (INV-02)."
Severity: #error
Expression: "(code.coding.where(system = 'http://snomed.info/sct' and (code = '11466000' or code = '236973005')).exists() or code.coding.where(system = 'http://hl7.org/fhir/sid/icd-10' and (code = 'O80' or code = 'O82')).exists()) implies (subject.resolve().gender = 'female' or subject.empty() or subject.resolve().gender.empty())"
