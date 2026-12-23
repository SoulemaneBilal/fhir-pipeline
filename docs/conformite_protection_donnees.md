# Note de Conformité : Protection des Données de Santé (Loi Togolaise n° 2019-014 & RGPD)

> **AVERTISSEMENT JURIDIQUE IMPORTANT** : la présente note décrit les mesures techniques et organisationnelles intégrées par conception (*Privacy by Design*) dans le projet open-source `fhir-pipeline`, lequel opère **exclusivement sur des données 100 % synthétiques** (`VAL-008`). Ce document constitue une synthèse d'ingénierie et **ne saurait se substituer à une consultation juridique**. Si vous envisagez d'adapter ce pipeline à des données cliniques réelles de patients, cette note **doit impérativement être relue et validée par un juriste habilité en droit togolais du numérique ainsi que par un Délégué à la Protection des Données (DPO)** avant tout traitement.

---

## 1. Périmètre du Projet et Statut des Données (`VAL-008`)

1. **Nature exclusivement synthétique des données actuelles** : l'intégralité des dossiers patients, séjours, constantes, ordonnances, vaccinations et indicateurs manipulés par `fhir-pipeline` est générée algorithmiquement (`src/generation/`, graine déterministe `seed=42`) ou extraite de jeux de démonstration publics anonymes. Aucune donnée à caractère personnel d'une personne physique réelle n'est collectée, stockée ou traitée dans ce dépôt.
2. **Objectif de la démarche de conformité** : concevoir dès l'architecture logicielle l'ensemble des garde-fous techniques exigés par le cadre légal togolais, africain et européen pour le traitement secondaire et l'interopérabilité de données de santé sensibles.

---

## 2. Cadre Juridique de Référence

### 2.1 Droit Togolais : Loi n° 2019-014 du 29 octobre 2019
La **Loi n° 2019-014 relative à la protection des données à caractère personnel** en République Togolaise (complétée par les textes encadrant la cybersécurité, l'ANCE-Togo et l'**IPDCP** - Instance de Protection des Données à Caractère Personnel) pose les obligations structurantes suivantes pour les données de santé :

- **Régime d'autorisation préalable (données sensibles)** : les données relatives à la santé figurent parmi les données sensibles dont le traitement requiert une **autorisation préalable** (ou avis conforme pour la recherche médicale et statistique d'intérêt public) auprès de l'**IPDCP** avant toute mise en production réelle.
- **Principes fondamentaux de traitement** :
  - *Licéité et loyauté* de la collecte ;
  - *Finalité déterminée, explicite et légitime* (soins, pilotage épidémiologique ou recherche autorisée, sans détournement ultérieur incompatible) ;
  - *Proportionnalité, pertinence et minimisation* des attributs collectés ;
  - *Exactitude et mise à jour* des données tout au long de leur cycle de vie ;
  - *Durée de conservation limitée* à l'accomplissement de la finalité poursuivie, suivie d'archivage anonymisé ou de suppression.
- **Obligation de sécurité et de confidentialité** : le responsable du traitement doit mettre en oeuvre les mesures physiques, logiques et organisationnelles empêchant la déformation, l'endommagement ou l'accès par des tiers non autorisés, incluant le contrôle d'accès strict et la traçabilité des consultations.
- **Encadrement des transferts transfrontaliers** : tout transfert de données personnelles de santé hors du territoire togolais (ou hors d'un État membre de la CEDEAO assurant un niveau de protection adéquat reconnu par l'IPDCP) est subordonné à l'autorisation de l'IPDCP et à des garanties contractuelles et cryptographiques appropriées.

### 2.2 Cadre Régional Africain : Convention de Malabo
La **Convention de l'Union Africaine sur la cybersécurité et la protection des données à caractère personnel** (adoptée à Malabo le 27 juin 2014 et ratifiée par le Togo) renforce l'interdiction de principe du traitement des données génétiques et de santé hors exceptions légales encadrées (soins médicaux sous secret professionnel, recherche scientifique autorisée, intérêt public sanitaire sous contrôle de l'autorité nationale).

### 2.3 Droit Européen : Règlement Général sur la Protection des Données (RGPD - UE 2016/679)
Applicable en cas de coopération scientifique internationale impliquant un responsable de traitement ou un sous-traitant établi dans l'Union européenne :

- **Article 5** : principes de licéité, limitation des finalités, minimisation des données, exactitude, limitation de la conservation, intégrité et confidentialité, responsabilité (*accountability*).
- **Articles 6 et 9 (§9.2.h, §9.2.i, §9.2.j)** : interdiction du traitement des données concernant la santé sauf base légale + exception spécifique (médecine préventive/prise en charge sanitaire, motifs d'intérêt public dans le domaine de la santé publique, ou recherche scientifique assortie des garanties de l'Article 89).
- **Article 25** : protection des données dès la conception (*Privacy by Design*) et par défaut (*Privacy by Default*).
- **Article 30** : tenue du registre des activités de traitement.
- **Article 32** : sécurité du traitement (pseudonymisation, chiffrement, confidentialité/intégrité/disponibilité, procédure de test et d'évaluation régulière de l'efficacité des mesures).
- **Articles 33 et 34** : détection et notification des violations de données dans les 72 heures.
- **Article 35** : Analyse d'Impact relative à la Protection des Données (**AIPD / DPIA**) obligatoire pour les traitements à grande échelle de données de santé.
- **Article 89 (§1)** : garanties appropriées pour la recherche scientifique et statistique (minimisation, pseudonymisation dès que la finalité le permet).

---

## 3. Cartographie des Mesures Techniques Implémentées dans `fhir-pipeline`

| Exigence Légale (Loi 2019-014 & RGPD) | Mesure Technique Implémentée dans le Pipeline | Composant / Preuve Vérifiable |
| :--- | :--- | :--- |
| **Zéro exposition de patients réels en R&D** (Loi 2019-014 ; RGPD Art. 25) | Utilisation exclusive d'une cohorte 100 % synthétique déterministe (`seed=42`) ; interdiction statutaire de charger des données réelles dans le dépôt (`VAL-008`). | `src/generation/`, `AGENT.md §2`, `docs/journal/A_VALIDER.md` |
| **Minimisation & non-collecte d'attributs ethniques/raciaux** (Loi 2019-014 ; RGPD Art. 5.1.c & Art. 9) | `race_concept_id = 0` et `ethnicity_concept_id = 0` maintenus volontairement dans OMOP CDM 5.4 ; exception formellement documentée dans le DQD (`DQD-COMP-009`, `DQD-COMP-010`). | `config/omop_dqd_rules.yaml`, `docs/reports/omop_dqd/dqd_report.md` |
| **Exactitude et traçabilité des rectifications** (Loi 2019-014 ; RGPD Art. 5.1.d) | Nettoyage déclaratif traçant 100 % des modifications cellule par cellule (`cleaning_audit_log.parquet`), quarantaine non destructive sans perte silencieuse (100 % réconcilié). | `src/cleaning/`, `src/validation/`, `docs/reports/before_after_report.md` |
| **Étanchéité données individuelles vs statistiques publiques** (`INV-04`, RGPD Art. 89) | Séparation physique stricte entre les dossiers cliniques individuels (FHIR/OMOP) et les agrégats statistiques DHIS2 (`MeasureReport` / `gold_dhis2_indicators.parquet`), sans identifiant patient. | `src/loading/dhis2_export.py`, `src/omop_etl/dqd.py` (`DQD-CONF-009`) |
| **Pseudonymisation cryptographique pour la recherche / IA** (RGPD Art. 32 & 89 ; `VAL-005`) | Hachage salé irréversible `HMAC-SHA256` (`PSEUDONYMIZATION_SALT >= 32` octets hors dépôt), suppression de 40 colonnes d'identifiants directs, scan bloquant anti-fuite avant écriture disque. | `config/ai_export_rules.yaml`, `src/export_ai/pseudonymizer.py`, `tests/test_export_ai.py` |
| **Généralisation des quasi-identifiants & mesure du k-anonymat** (RGPD Art. 25 & 89) | Généralisation de l'âge en 6 tranches plafonnées à `65+`, des dates au mois/trimestre (`YYYY-MM`/`YYYY-Q#`), des districts aux 6 régions sanitaires, des structures à leur niveau (`CHU/CHR/CMS/USP`), et publication honnête du `k_min` dans la Datasheet. | `src/export_ai/builder.py`, `docs/reports/ai_datasheet.md` |
| **Contrôle d'accès à l'entrepôt FHIR R4** (Loi 2019-014 ; RGPD Art. 32) | Médiation par défaut via la passerelle **OpenHIM** authentifiée (canal privé restreint au rôle `togo-fhir-pipeline`, ADR D-06) ; liaison réseau locale `127.0.0.1` sur `hapi-fhir`, `postgres` et `mongodb` ; garde-fou Bearer/Basic sur `/fhir` (`HAPI_FHIR_AUTH_TOKEN`, rejets HTTP `401/403`). | `docker-compose.yml`, `docker/openhim/`, `src/security/access_control.py` |
| **Journal d'accès intègre et sans fuite PII** (Loi 2019-014 ; RGPD Art. 32 ; IHE ATNA) | Journalisation NDJSON *append-only* (`logs/access_audit.jsonl`, hors Git) de chaque lecture, recherche, transaction et tentative refusée `401/403` ; masquage automatique des paramètres nominatifs (`[REDACTED]`) ; chaînage cryptographique SHA-256 vérifiable (`pipeline security verify-access-log`). | `src/security/access_log.py`, `tests/test_security.py` |
| **Gestion des secrets hors dépôt & contrôle continu en CI** (RGPD Art. 32) | Aucun mot de passe codé en dur dans le dépôt ; `.env` exclu par `.gitignore` ; garde-fou bloquant les gabarits `CHANGE_ME_DEV_ONLY_*` en `ENVIRONMENT=production` ; double analyse automatique en CI (`pipeline security scan-secrets --strict` + **Gitleaks**). | `.env.example`, `src/security/secret_scanner.py`, `src/security/env_guard.py`, `.gitleaks.toml`, `.github/workflows/ci.yml` |

---

## 4. Exercice des Droits des Personnes Concernées (en Cas d'Usage Réel Ultérieur)

En droit togolais (Loi n° 2019-014) comme sous le RGPD (Chapitre III, Art. 12 à 22), un déploiement sur données réelles devra garantir :

1. **Droit à l'information et transparence** : affichage clair dans les formations sanitaires (USP, CMS, CHR, CHU) des finalités du dossier partagé et des traitements statistiques/recherche, avec mention des coordonnées du responsable de traitement et des modalités de saisine de l'IPDCP.
2. **Droit d'accès et de portabilité** : pris en charge nativement par le standard HL7 FHIR R4 (`GET /Patient/{id}/$everything` ou export Bundle JSON standardisé).
3. **Droit de rectification** : mise à jour idempotente par transaction `PUT` FHIR R4 avec conservation de l'historique d'audit réglementaire.
4. **Droit d'opposition et gestion du consentement** : modélisé dès le Guide d'Implémentation FHIR Togo (Étape 11) via l'extension `TogoConsentMode` sur `TogoPatient`, permettant de filtrer les dossiers exclus des exports secondaires OMOP / IA.
5. **Droit à l'effacement / déréférencement secondaire** : grâce à la table de correspondance isolée (`omop_id_crosswalk.parquet`, conservée uniquement dans l'environnement sécurisé d'intégration) et au hachage déterministe HMAC-SHA256, le retrait d'un patient de la source régénère proprement les jeux secondaires sans résidu nominatif.

---

## 5. Prérequis Obligatoires avant Tout Passage sur Données Réelles (Liste de Contrôle)

Avant d'ingérer la moindre donnée réelle de santé en République Togolaise, les **10 actions bloquantes** suivantes devront être accomplies et validées humainement :

1. **Consultation juridique et désignation d'un DPO** : relecture formelle de l'architecture et de la présente note par un juriste spécialisé en droit togolais et désignation officielle d'un DPO déclaré à l'IPDCP.
2. **Dossier d'autorisation préalable IPDCP** : dépôt et obtention formelle de l'autorisation de l'Instance de Protection des Données à Caractère Personnel (et avis du Comité de Bioéthique pour la Recherche en Santé - CBRS en cas de recherche).
3. **Analyse d'Impact (AIPD / DPIA)** : réalisation d'une AIPD complète couvrant les risques de ré-identification, y compris le relèvement du seuil de k-anonymat (`k >= 5` par suppression ou agrégation des cellules rares signalées dans `docs/reports/ai_datasheet.md`).
4. **Hébergement souverain et conformité CEDEAO** : déploiement sur une infrastructure qualifiée située au Togo (ou disposant d'une autorisation explicite de transfert de l'IPDCP), sans utilisation de serveurs de démonstration publics (`play.dhis2.org` est déjà bloqué en écriture par garde-fou logiciel).
5. **Chiffrement en transit (TLS 1.3 / mTLS)** : activation obligatoire de HTTPS / mTLS entre les connecteurs sources, OpenHIM Core, HAPI FHIR et PostgreSQL (`verify_tls=True`).
6. **Chiffrement au repos et gestion des clés (HSM / KMS)** : chiffrement des volumes persistants PostgreSQL/MongoDB/Parquet (LUKS / TDE) et stockage du sel `PSEUDONYMIZATION_SALT` dans un gestionnaire de secrets dédié (Vault / KMS) avec politique de rotation documentée (`VAL-005`).
7. **Authentification forte et RBAC fin sur HAPI FHIR** : déploiement d'un fournisseur d'identité OpenID Connect / SMART on FHIR (ex. Keycloak) devant OpenHIM et isolation réseau stricte du conteneur HAPI FHIR (réseau Docker `internal: true` sans aucun port publié sur l'hôte).
8. **Externalisation immuable des journaux d'accès** : expédition en temps réel de `logs/access_audit.jsonl` vers un puits SIEM en écriture seule (WORM) distinct du serveur applicatif.
9. **Politique de rétention et de purge automatisée** : paramétrage des durées légales de conservation par couche (purge automatique des fichiers bruts `data/raw/` et des quarantaines après traitement).
10. **Procédure de gestion des incidents et notification** : protocole opérationnel de réponse à incident cyber (liaison CERT national / ANCE-Togo, notification IPDCP et personnes concernées).
