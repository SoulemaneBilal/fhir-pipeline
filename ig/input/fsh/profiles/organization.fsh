Profile: TogoOrganization
Parent: Organization
Id: togo-organization
Title: "Profil TogoOrganization - Organisation et Structure Sanitaire"
Description: "Profil national pour les entités administratives de santé (MSHP, DRS, districts, hôpitaux) avec hiérarchie administrative partOf."
* ^url = "http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-organization"
* ^status = #active

* identifier 0..* MS
* active 0..1 MS
* type 0..* MS
* name 1..1 MS
* partOf 0..1 MS
* partOf only Reference(TogoOrganization)
* address 0..* MS
* extension contains
    LocalFacilityIdentifier named localFacilityId 0..1 MS and
    HealthDistrictReference named healthDistrict 0..1 MS
