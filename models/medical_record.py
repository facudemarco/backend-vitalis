from pydantic import BaseModel, Field, model_validator, field_validator
from typing import Optional, List, Any, Literal
import json
from datetime import datetime
import math
import re
from decimal import Decimal

# -------------------------------------------------------------------
# Tablas individuales
# -------------------------------------------------------------------

class MedicalRecordBucodentalExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    protesis: Optional[bool] = None # tinyint(1)
    caries: Optional[bool] = None
    encias_alteradas: Optional[bool] = None
    dentadura_parcial: Optional[bool] = None
    observations: Optional[str] = None

class MedicalRecordCardiovascularExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    freq_cardiaca: Optional[float] = None
    tension_arterial: Optional[float] = None
    ritmo_irregular: Optional[bool] = None
    ruidos_alterados: Optional[bool] = None
    extrasistoles: Optional[bool] = None
    soplos: Optional[bool] = None
    pulsos_perifericos_ausentes: Optional[bool] = None
    varices: Optional[bool] = None
    observations: Optional[str] = None
    hta: Optional[bool] = None

class MedicalRecordClinicalExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    talla: Optional[float] = None
    peso: Optional[float] = None
    saturacion: Optional[float] = None
    imc: Optional[float] = None
    ta_min: Optional[float] = None
    ta_max: Optional[float] = None

    @field_validator("talla", "peso", "saturacion", "imc", "ta_min", "ta_max", mode="before")
    @classmethod
    def normalize_measurement(cls, value, info):
        if value is None or isinstance(value, str) and not value.strip():
            return None
        units = {"talla": "cm", "peso": "kg", "saturacion": "%", "imc": "", "ta_min": "mmHg", "ta_max": "mmHg"}
        unit = units[info.field_name]
        if isinstance(value, Decimal):
            # DECIMAL columns can return trailing zeroes even for an old valid BMI.
            raw = format(value, "f")
            if "." in raw:
                raw = raw.rstrip("0").rstrip(".")
        else:
            raw = str(value).strip() if isinstance(value, (str, float, int)) and not isinstance(value, bool) else ""
        match = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*" + (rf"(?:{re.escape(unit)})?" if unit else ""), raw, re.IGNORECASE)
        if not match:
            raise ValueError(f"Ingresá un número válido{f' en {unit}' if unit else ''}.")
        number = match.group(1).replace(",", ".")
        parsed = float(number)
        if not math.isfinite(parsed):
            raise ValueError("Ingresá un número finito.")
        return parsed

class MedicalRecordClinicalExamInput(MedicalRecordClinicalExam):
    @field_validator("imc")
    @classmethod
    def validate_imc_precision(cls, value):
        # Restrict new writes while allowing older records to be read unchanged.
        if value is not None and Decimal(str(value)).as_tuple().exponent < -2:
            raise ValueError("El IMC admite un entero o hasta dos decimales.")
        return value

class MedicalRecordData(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    complete_name: Optional[str] = None
    company_name: Optional[str] = None
    education_level: Optional[Literal["Primarios", "Secundarios", "Terciarios"]] = None
    sector: Optional[str] = Field(default=None, max_length=255)
    age: Optional[str] = Field(default=None, pattern=r"^(?:[1-9][0-9]?|1[0-4][0-9]|150)$")
    dni: Optional[int] = None
    address: Optional[str] = None
    date_of_birthday: Optional[str] = None
    nacionality: Optional[str] = None
    email: Optional[str] = None
    civil_status: Optional[str] = None
    phone: Optional[int] = None
    sons: Optional[int] = None
    tasks: Optional[str] = None

    @field_validator("education_level", mode="before")
    @classmethod
    def normalize_optional_education(cls, value):
        if not isinstance(value, str):
            return value
        normalized = value.strip()
        if normalized.casefold() in {"", "sin especificar", "no especificado", "no especificada", "no aplica", "-"}:
            return None
        return normalized

    @field_validator("age", mode="before")
    @classmethod
    def normalize_optional_age(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return None
            match = re.fullmatch(r"([1-9][0-9]?|1[0-4][0-9]|150)(?:\s*años?)?", value, re.IGNORECASE)
            if match:
                return match.group(1)
        return value

class MedicalRecordDataImg(BaseModel):
    id: Optional[str] = None
    medical_record_data_id: Optional[str] = None
    url: Optional[str] = None

class MedicalRecordDerivations(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    derivations_lastname_especialists: Optional[str] = None

class MedicalRecordDigestiveExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    cicatrices_quirurgicas: Optional[bool] = None
    hemorroides: Optional[bool] = None
    dolores_abdominales: Optional[bool] = None
    hepatomegalia: Optional[bool] = None
    esplenomegalia: Optional[bool] = None
    adenopatias: Optional[bool] = None
    hernias: Optional[bool] = None
    observations: Optional[str] = None

class MedicalRecordEvaluationType(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    preocupational_exam: Optional[bool] = None
    graduation_exam: Optional[bool] = None
    post_enf_prolonged: Optional[bool] = None
    periodic_exams: Optional[bool] = None
    laboral_change_position: Optional[bool] = None
    sport_physical_aptitude: Optional[bool] = None
    examen_psicofisico: Optional[bool] = None
    other_boolean: Optional[bool] = None
    other: Optional[str] = None


class MedicalRecordFamilyHistory(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    father_alive: Optional[bool] = None
    mother_alive: Optional[bool] = None
    brothers_alive: Optional[bool] = None
    sisters_alive: Optional[bool] = None
    husband_alive: Optional[bool] = None
    sons_alive: Optional[bool] = None
    mental_illnesses: Optional[bool] = None
    cardiovascular_illnesses: Optional[bool] = None
    kidney_problems: Optional[bool] = None
    digestive_problems: Optional[bool] = None
    asma: Optional[bool] = None
    tuberculosis: Optional[bool] = None
    diabetes: Optional[bool] = None
    reumatism: Optional[bool] = None
    cancer: Optional[bool] = None
    cancer_type: Optional[str] = None
    observations: Optional[str] = None

class MedicalRecordGenitourinarioExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    women_alteraciones_mamarias: Optional[bool] = None
    women_alteraciones_ginecologicas: Optional[bool] = None
    women_fum: Optional[bool] = None
    women_fum_date: Optional[str] = None
    women_dolores_menstruales: Optional[bool] = None
    women_flujos_alterados: Optional[bool] = None
    women_anticonceptivos: Optional[bool] = None
    women_parto_normal: Optional[bool] = None
    women_abortos: Optional[bool] = None
    women_cesarea: Optional[bool] = None
    men_alteraciones_mamarias: Optional[bool] = None
    men_alteraciones_testiculares: Optional[bool] = None
    observations: Optional[str] = None

class MedicalRecordHabits(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    diet: Optional[bool] = None
    smoke: Optional[bool] = None
    smoke_quantity: Optional[int] = None
    alcoholic_drinks: Optional[bool] = None
    alcoholic_drinks_quantity: Optional[str] = None
    drugs: Optional[bool] = None
    drugs_type: Optional[str] = None
    sleep_alteration: Optional[bool] = None
    sleep_hours: Optional[int] = None
    daily_diet: Optional[bool] = None
    diet_type: Optional[str] = None
    physic_activity: Optional[bool] = None
    physic_activity_type: Optional[str] = None
    frequency: Optional[str] = None

class MedicalRecordHeadExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    alteration_movility: Optional[bool] = None
    latidos_carotideos_alterados: Optional[bool] = None
    tumoraciones_tiroideas: Optional[bool] = None
    adenopatias: Optional[bool] = None
    observations: Optional[str] = None
    mallampati: Optional[str] = None

class MedicalRecordImmunizations(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    sars_cov_2: Optional[bool] = None
    sars_cov_2_dosis: Optional[int] = None
    fha: Optional[bool] = None
    triple_adultos_tetanos: Optional[bool] = None
    hepatitis_a: Optional[bool] = None
    hepatitis_b: Optional[bool] = None
    dengue: Optional[bool] = None
    fiebre_amarilla: Optional[bool] = None
    meningitis: Optional[bool] = None
    

class MedicalRecordLaboralContacts(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    dusty_environment: Optional[bool] = None
    dusty_environment_date: Optional[str] = None
    noisy_environment: Optional[bool] = None
    noisy_environment_date: Optional[str] = None
    animal_products: Optional[bool] = None
    animal_products_date: Optional[str] = None
    chemicals_products: Optional[bool] = None
    chemicals_products_date: Optional[str] = None
    ionizing_radiation: Optional[bool] = None
    ionizing_radiation_date: Optional[str] = None
    other_contamination: Optional[bool] = None
    other_contamination_date: Optional[str] = None

class MedicalRecordLaboralExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    physical: Optional[bool] = None
    chemical: Optional[bool] = None
    biological: Optional[bool] = None
    ergonomic: Optional[bool] = None
    others: Optional[bool] = None
    observations: Optional[str] = None

class MedicalRecordLaboralHistory(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    done_tasks: Optional[str] = None

class MedicalRecordNeuroClinicalExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    desorientado: Optional[bool] = None
    motilidad_alterada: Optional[bool] = None
    sensibilidad_alterada: Optional[bool] = None
    reflejos_alterados: Optional[bool] = None
    apraxia: Optional[bool] = None
    ataxia: Optional[bool] = None
    observations: Optional[str] = None
    stop_bang_snoring: Optional[bool] = None
    stop_bang_tiredness: Optional[bool] = None
    stop_bang_observed_apnea: Optional[bool] = None
    stop_bang_hypertension: Optional[bool] = None
    stop_bang_bmi_over_35: Optional[bool] = None
    stop_bang_age_over_50: Optional[bool] = None
    stop_bang_neck_circumference: Optional[bool] = None
    stop_bang_male: Optional[bool] = None
    sleep_disorder_snoring: Optional[bool] = None
    sleep_disorder_smoking: Optional[bool] = None
    sleep_disorder_hta: Optional[bool] = None
    sleep_disorder_obesity: Optional[bool] = None
    sleep_disorder_short_neck: Optional[bool] = None
    sleep_disorder_mallampati_3_4: Optional[bool] = None
    sleep_disorder_stop_bang: Optional[bool] = None

class MedicalRecordOphthalmology(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    consulted_ophthalmologist: Optional[bool] = None
    vision_disease: Optional[bool] = None
    vision_treatment: Optional[bool] = None
    vision_surgery: Optional[bool] = None
    vision_surgery_details: Optional[str] = None
    glasses_or_contacts: Optional[bool] = None
    medications: Optional[bool] = None
    medications_details: Optional[str] = None
    monocular_vision: Optional[bool] = None
    anisometropia: Optional[bool] = None
    night_vision: Optional[str] = None
    twilight_vision: Optional[str] = None
    glare_readaptation: Optional[str] = None
    ocular_movement_extrinsic: Optional[bool] = None
    ocular_movement_intrinsic: Optional[bool] = None
    visual_field_od: Optional[str] = None
    visual_field_oi: Optional[str] = None
    bmc_conjunctivas: Optional[str] = None
    bmc_cornea: Optional[str] = None
    bmc_lens: Optional[str] = None
    ocular_tension_od: Optional[str] = None
    ocular_tension_oi: Optional[str] = None
    fundus_od: Optional[str] = None
    fundus_oi: Optional[str] = None
    fundus_dilation: Optional[bool] = None
    ishihara: Optional[str] = None
    trcs: Optional[str] = None
    farnsworth: Optional[str] = None
    head_neck: Optional[str] = None

class MedicalRecordOftalmologicoExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    sc_od_nearby: Optional[float] = None
    sc_oi_nearby: Optional[float] = None
    cc_od_nearby: Optional[float] = None
    cc_oi_nearby: Optional[float] = None
    sc_od_distant: Optional[float] = None
    sc_oi_distant: Optional[float] = None
    cc_od_distant: Optional[float] = None
    cc_oi_distant: Optional[float] = None
    eyes_alterations: Optional[bool] = None
    discromatopsia: Optional[bool] = None
    observations: Optional[str] = None

class MedicalRecordOrlExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    faringe_pathology: Optional[bool] = None
    amigdalas_pathology: Optional[bool] = None
    voice_alterations: Optional[bool] = None
    rinitis: Optional[bool] = None
    audition_disorders: Optional[bool] = None
    adenopatias: Optional[bool] = None
    observations: Optional[str] = None

class MedicalRecordOsteoarticularExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    column_movilidad_alterada: Optional[bool] = None
    column_puntos_dolorosos: Optional[bool] = None
    column_escoliosis: Optional[bool] = None
    column_cifosis: Optional[bool] = None
    column_lordosis: Optional[bool] = None
    dolor_articular: Optional[bool] = None
    limitacion_movimientos: Optional[bool] = None
    tono_trofismo: Optional[bool] = None
    amputaciones: Optional[bool] = None
    movilidad_hombro_alterado: Optional[bool] = None
    movilidad_codo_alterado: Optional[bool] = None
    movilidad_muñeca_alterado: Optional[bool] = None
    movilidad_mano_alterado: Optional[bool] = None
    movilidad_cadera_alterado: Optional[bool] = None
    movilidad_rodilla_alterado: Optional[bool] = None
    movilidad_pie_alterado: Optional[bool] = None
    observations: Optional[str] = None

class MedicalRecordPersonalHistory(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    internations: Optional[bool] = None
    internations_motive: Optional[str] = None
    covid: Optional[bool] = None
    fha: Optional[bool] = None
    dengue: Optional[bool] = None
    medications: Optional[bool] = None
    medications_details: Optional[str] = None
    malformations: Optional[bool] = None
    malformations_details: Optional[str] = None

class MedicalRecordPreviousProblems(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    head_pain: Optional[bool] = None
    seizures: Optional[bool] = None
    dizziness_or_fainting: Optional[bool] = None
    excesive_nervious: Optional[bool] = None
    memory_loss: Optional[bool] = None
    eyes_problems: Optional[bool] = None
    ear_problems: Optional[bool] = None
    mouth_problems: Optional[bool] = None
    skin_diseases: Optional[bool] = None
    allergies: Optional[bool] = None
    sinusitis: Optional[bool] = None
    asma: Optional[bool] = None
    long_cough: Optional[bool] = None
    tuberculosis: Optional[bool] = None
    chest_pain: Optional[bool] = None
    insufficient_air: Optional[bool] = None
    palpitations: Optional[bool] = None
    high_or_low_pressure: Optional[bool] = None
    digestive_problems: Optional[bool] = None
    others_boolean: Optional[bool] = None
    others: Optional[str] = None
    hepatitis: Optional[bool] = None
    hernias: Optional[bool] = None
    hemorroides: Optional[bool] = None
    difficulty_pee: Optional[bool] = None
    amputations: Optional[bool] = None
    bone_breaks: Optional[bool] = None
    neck_pain: Optional[bool] = None
    back_or_waist_pain: Optional[bool] = None
    shoulders_elbows_wrists_pain: Optional[bool] = None
    hips_knees_ankles_pain: Optional[bool] = None
    plane_feet: Optional[bool] = None
    varices: Optional[bool] = None
    diabetes: Optional[bool] = None
    fiebre_reumatica: Optional[bool] = None
    chagas: Optional[bool] = None
    sexual_transmition_diseases: Optional[bool] = None
    cancer: Optional[bool] = None
    medication_actually: Optional[bool] = None
    medication_type: Optional[str] = None

class MedicalRecordPsychiatricClinicalExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    alteraciones_conducta: Optional[bool] = None
    nerviosismo_excesivo: Optional[bool] = None
    depresion_psicomotriz: Optional[bool] = None
    timidez_excesiva: Optional[bool] = None
    observations: Optional[str] = None

class MedicalRecordRecomendations(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    apto: Optional[bool] = None
    apto_preexistencia_no_condiciona: Optional[bool] = None
    apto_preexistencia_condiciona: Optional[bool] = None
    no_apto_definitivo: Optional[bool] = None
    no_apto_temporal: Optional[bool] = None
    retenido: Optional[bool] = None
    duracion: Optional[str] = None
    observations: Optional[str] = None

class MedicalRecordRespiratorioExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    freq_respiratoria: Optional[float] = None
    deformaciones_toracicas: Optional[bool] = None
    rales: Optional[bool] = None
    roncus: Optional[bool] = None
    murmullo_vesicular: Optional[bool] = None
    adenopatias: Optional[bool] = None
    proceso_agudo: Optional[bool] = None
    observations: Optional[str] = None

class MedicalRecordSignatures(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    url: Optional[str] = None
    professional_id: Optional[str] = None
    created_at: Optional[datetime] = None

class MedicalRecordLaboralSignatures(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    url: Optional[str] = None
    professional_id: Optional[str] = None
    created_at: Optional[datetime] = None
    
class MedicalRecordPatientSignatures(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    url: Optional[str] = None
    patient_id: Optional[str] = None
    created_at: Optional[datetime] = None
    
class MedicalRecordMedicalResponsableSignatures(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    url: Optional[str] = None
    professional_id: Optional[str] = None
    created_at: Optional[datetime] = None

class MedicalRecordSkinExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    skin_alteration: Optional[bool] = None
    piercing: Optional[bool] = None
    tattoo: Optional[bool] = None
    cicatrices: Optional[bool] = None
    observations: Optional[str] = None

class MedicalRecordStudies(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    rx_torax_frente: Optional[bool] = None
    rx_columna_lumbo_sacra_frente: Optional[bool] = None
    rx_columna_cervical_frente: Optional[bool] = None
    electro: Optional[bool] = None
    audiometria: Optional[bool] = None
    psicotecnico: Optional[bool] = None
    espirometria: Optional[bool] = None
    ergometria: Optional[bool] = None
    evaluation_oftalmologica: Optional[bool] = None
    psicometria: Optional[bool] = None
    electroencefalograma: Optional[bool] = None
    laboratorio: Optional[bool] = None
    drogas_abuso: Optional[bool] = None
    test_cereal: Optional[bool] = None
    examen_fisico: Optional[bool] = None
    observations: Optional[str] = None

class MedicalRecordSurgerys(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    apendice: Optional[bool] = None
    apendice_date: Optional[str] = None
    amigdala: Optional[bool] = None
    amigdala_date: Optional[str] = None
    hernia: Optional[bool] = None
    hernia_date: Optional[str] = None
    varices: Optional[bool] = None
    varices_date: Optional[str] = None
    vesicula: Optional[bool] = None
    vesicula_date: Optional[str] = None
    columna: Optional[bool] = None
    columna_date: Optional[str] = None
    testiculos: Optional[bool] = None
    testiculos_date: Optional[str] = None
    others: Optional[bool] = None
    others_date: Optional[str] = None
    others_description: Optional[str] = None

class MedicalRecordCuestionarioRiesgos(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    company_name: Optional[str] = None
    complete_name: Optional[str] = None
    dni: Optional[int] = None
    age: Optional[int] = None
    weight: Optional[float] = None
    es_apto: Optional[bool] = None
    no_es_apto: Optional[bool] = None
    observations: Optional[str] = None

class MedicalRecordDdjj(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    last_year_mareos_vertigo_desmayos: Optional[bool] = None
    pico_presion_arterial: Optional[bool] = None
    golpe_severo_craneo: Optional[bool] = None
    trastornos_depresivos_fobias: Optional[bool] = None
    inseguridad_trabajos_altura: Optional[bool] = None
    epilepsias_convulsiones: Optional[bool] = None
    medicacion_neurologica: Optional[bool] = None
    hipoglucemia: Optional[bool] = None
    caidas: Optional[bool] = None
    inseguridad_conduccion: Optional[bool] = None
    observations: Optional[str] = None

class MedicalRecordNeuroMedicalExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    test_dedo_nariz_normal: Optional[bool] = None
    test_dedo_nariz_anormal: Optional[bool] = None
    test_dedo_nariz_description: Optional[str] = None
    test_romberg_normal: Optional[bool] = None
    test_romberg_anormal: Optional[bool] = None
    test_romberg_description: Optional[str] = None
    test_seguimiento_ocular_normal: Optional[bool] = None
    test_seguimiento_ocular_anormal: Optional[bool] = None
    test_seguimiento_ocular_description: Optional[str] = None
    exam_miembro_sup_normal: Optional[bool] = None
    exam_miembro_sup_anormal: Optional[bool] = None
    exam_miembro_sup_description: Optional[str] = None
    exam_miembro_inf_normal: Optional[bool] = None
    exam_miembro_inf_anormal: Optional[bool] = None
    exam_miembro_inf_description: Optional[str] = None

class MedicalRecordOftalmologicoMedicalExam(BaseModel):
    id: Optional[str] = None
    medical_record_id: Optional[str] = None
    visual_cercana_oi: Optional[str] = None
    visual_cercana_od: Optional[str] = None
    visual_cercana_binocular: Optional[str] = None
    visual_lejana_oi: Optional[str] = None
    visual_lejana_od: Optional[str] = None
    visual_lejana_binocular: Optional[str] = None
    discriminacion_colores_oi: Optional[str] = None
    discriminacion_colores_od: Optional[str] = None
    discriminacion_colores_binocular: Optional[str] = None
    campimetria_oi: Optional[str] = None
    campimetria_od: Optional[str] = None
    campimetria_binocular: Optional[str] = None
    dictamen: Optional[str] = None

# -------------------------------------------------------------------
# Request / Response Unificados
# -------------------------------------------------------------------

class MedicalRecordFullRequest(BaseModel):
    # medical_record (parent) NO TIENE CAMPOS PROPIOS MÁS QUE IDs en el SQL
    
    medical_record_bucodental_exam: Optional[MedicalRecordBucodentalExam] = Field(None, description="**Medical Record Bucodental Exam**")
    medical_record_cardiovascular_exam: Optional[MedicalRecordCardiovascularExam] = Field(None, description="**Medical Record Cardiovascular Exam**")
    medical_record_clinical_exam: Optional[MedicalRecordClinicalExamInput] = Field(None, description="**Medical Record Clinical Exam**")
    medical_record_data: Optional[MedicalRecordData] = Field(None, description="**Medical Record Data**")
    medical_record_data_img: Optional[MedicalRecordDataImg] = Field(None, description="**Medical Record Data Img**")
    medical_record_derivations: Optional[MedicalRecordDerivations] = Field(None, description="**Medical Record Derivations**")
    medical_record_digestive_exam: Optional[MedicalRecordDigestiveExam] = Field(None, description="**Medical Record Digestive Exam**")
    medical_record_evaluation_type: Optional[MedicalRecordEvaluationType] = Field(None, description="**Medical Record Evaluation Type**")
    medical_record_family_history: Optional[MedicalRecordFamilyHistory] = Field(None, description="**Medical Record Family History**")
    medical_record_genitourinario_exam: Optional[MedicalRecordGenitourinarioExam] = Field(None, description="**Medical Record Genitourinario Exam**")
    medical_record_habits: Optional[MedicalRecordHabits] = Field(None, description="**Medical Record Habits**")
    medical_record_head_exam: Optional[MedicalRecordHeadExam] = Field(None, description="**Medical Record Head Exam**")
    medical_record_immunizations: Optional[MedicalRecordImmunizations] = Field(None, description="**Medical Record Immunizations**")
    medical_record_laboral_contacts: Optional[MedicalRecordLaboralContacts] = Field(None, description="**Medical Record Laboral Contacts**")
    medical_record_laboral_exam: Optional[MedicalRecordLaboralExam] = Field(None, description="**Medical Record Laboral Exam**")
    medical_record_laboral_history: Optional[MedicalRecordLaboralHistory] = Field(None, description="**Medical Record Laboral History**")
    medical_record_neuro_clinical_exam: Optional[MedicalRecordNeuroClinicalExam] = Field(None, description="**Medical Record Neuro Clinical Exam**")
    medical_record_ophthalmology: Optional[MedicalRecordOphthalmology] = Field(None, description="**Medical Record Ophthalmology**")
    medical_record_oftalmologico_exam: Optional[MedicalRecordOftalmologicoExam] = Field(None, description="**Medical Record Oftalmologico Exam**")
    medical_record_orl_exam: Optional[MedicalRecordOrlExam] = Field(None, description="**Medical Record Orl Exam**")
    medical_record_osteoarticular_exam: Optional[MedicalRecordOsteoarticularExam] = Field(None, description="**Medical Record Osteoarticular Exam**")
    medical_record_personal_history: Optional[MedicalRecordPersonalHistory] = Field(None, description="**Medical Record Personal History**")
    medical_record_previous_problems: Optional[MedicalRecordPreviousProblems] = Field(None, description="**Medical Record Previous Problems**")
    medical_record_psychiatric_clinical_exam: Optional[MedicalRecordPsychiatricClinicalExam] = Field(None, description="**Medical Record Psychiatric Clinical Exam**")
    medical_record_recomendations: Optional[MedicalRecordRecomendations] = Field(None, description="**Medical Record Recomendations**")
    medical_record_respiratorio_exam: Optional[MedicalRecordRespiratorioExam] = Field(None, description="**Medical Record Respiratorio Exam**")
    # medical_record_signatures: Se maneja aparte con la imagen
    medical_record_skin_exam: Optional[MedicalRecordSkinExam] = Field(None, description="**Medical Record Skin Exam**")
    medical_record_studies: Optional[MedicalRecordStudies] = Field(None, description="**Medical Record Studies**")
    medical_record_surgerys: Optional[MedicalRecordSurgerys] = Field(None, description="**Medical Record Surgerys**")
    medical_record_cuestionario_riesgos: Optional[MedicalRecordCuestionarioRiesgos] = Field(None, description="** Medical Record Cuestionario Riesgos")
    medical_record_ddjj: Optional[MedicalRecordDdjj] = Field(None, description="** Medical Record DDJJ")
    medical_record_neuro_medical_exam: Optional[MedicalRecordNeuroMedicalExam] = Field(None, description="**Medical Record Neuro Medical Exam**")
    medical_record_oftalmologico_medical_exam: Optional[MedicalRecordOftalmologicoMedicalExam] = Field(None, description="**Medical Record Oftalmologico Medical Exam**")

    @model_validator(mode='before')
    @classmethod
    def validate_to_json(cls, value: Any) -> Any:
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as e:
                raise ValueError(f"Invalid JSON string: {e}")

        # HTML inputs can submit empty numeric fields as "". Convert blank values
        # before Pydantic validates nested Optional[int]/Optional[float] fields.
        # This also normalizes blank optional text inputs and Swagger placeholders.
        def normalize_empty_fields(item: Any) -> Any:
            if isinstance(item, dict):
                return {key: normalize_empty_fields(field_value) for key, field_value in item.items()}
            if isinstance(item, list):
                return [normalize_empty_fields(field_value) for field_value in item]
            if isinstance(item, str):
                normalized = item.strip()
                if not normalized or normalized.casefold() == "string":
                    return None
            return item

        return normalize_empty_fields(value)

class MedicalRecordFullResponse(BaseModel):
    medical_record_ophthalmology: Optional[MedicalRecordOphthalmology] = None
    id: str
    patient_id: str
    
    medical_record_bucodental_exam: Optional[MedicalRecordBucodentalExam] = Field(None, description="**Medical Record Bucodental Exam**")
    medical_record_cardiovascular_exam: Optional[MedicalRecordCardiovascularExam] = Field(None, description="**Medical Record Cardiovascular Exam**")
    medical_record_clinical_exam: Optional[MedicalRecordClinicalExam] = Field(None, description="**Medical Record Clinical Exam**")
    medical_record_data: Optional[MedicalRecordData] = Field(None, description="**Medical Record Data**")
    medical_record_data_img: Optional[MedicalRecordDataImg] = Field(None, description="**Medical Record Data Img**")
    medical_record_derivations: Optional[MedicalRecordDerivations] = Field(None, description="**Medical Record Derivations**")
    medical_record_digestive_exam: Optional[MedicalRecordDigestiveExam] = Field(None, description="**Medical Record Digestive Exam**")
    medical_record_evaluation_type: Optional[MedicalRecordEvaluationType] = Field(None, description="**Medical Record Evaluation Type**")
    medical_record_family_history: Optional[MedicalRecordFamilyHistory] = Field(None, description="**Medical Record Family History**")
    medical_record_genitourinario_exam: Optional[MedicalRecordGenitourinarioExam] = Field(None, description="**Medical Record Genitourinario Exam**")
    medical_record_habits: Optional[MedicalRecordHabits] = Field(None, description="**Medical Record Habits**")
    medical_record_head_exam: Optional[MedicalRecordHeadExam] = Field(None, description="**Medical Record Head Exam**")
    medical_record_immunizations: Optional[MedicalRecordImmunizations] = Field(None, description="**Medical Record Immunizations**")
    medical_record_laboral_contacts: Optional[MedicalRecordLaboralContacts] = Field(None, description="**Medical Record Laboral Contacts**")
    medical_record_laboral_exam: Optional[MedicalRecordLaboralExam] = Field(None, description="**Medical Record Laboral Exam**")
    medical_record_laboral_history: Optional[MedicalRecordLaboralHistory] = Field(None, description="**Medical Record Laboral History**")
    medical_record_neuro_clinical_exam: Optional[MedicalRecordNeuroClinicalExam] = Field(None, description="**Medical Record Neuro Clinical Exam**")
    medical_record_oftalmologico_exam: Optional[MedicalRecordOftalmologicoExam] = Field(None, description="**Medical Record Oftalmologico Exam**")
    medical_record_orl_exam: Optional[MedicalRecordOrlExam] = Field(None, description="**Medical Record Orl Exam**")
    medical_record_osteoarticular_exam: Optional[MedicalRecordOsteoarticularExam] = Field(None, description="**Medical Record Osteoarticular Exam**")
    medical_record_personal_history: Optional[MedicalRecordPersonalHistory] = Field(None, description="**Medical Record Personal History**")
    medical_record_previous_problems: Optional[MedicalRecordPreviousProblems] = Field(None, description="**Medical Record Previous Problems**")
    medical_record_psychiatric_clinical_exam: Optional[MedicalRecordPsychiatricClinicalExam] = Field(None, description="**Medical Record Psychiatric Clinical Exam**")
    medical_record_recomendations: Optional[MedicalRecordRecomendations] = Field(None, description="**Medical Record Recomendations**")
    medical_record_respiratorio_exam: Optional[MedicalRecordRespiratorioExam] = Field(None, description="**Medical Record Respiratorio Exam**")
    medical_record_signatures: Optional[MedicalRecordSignatures] = Field(None, description="**Medical Record Signatures**")
    medical_record_laboral_signatures: Optional[MedicalRecordLaboralSignatures] = Field(None, description="**Medical Record Laboral Signatures**")
    medical_record_patient_signatures: Optional[MedicalRecordPatientSignatures] = Field(None, description="**Medical Record Patient Signatures**")
    medical_record_medical_responsable_signatures: Optional[MedicalRecordMedicalResponsableSignatures] = Field(None, description="**Medical Record Medical Responsable Signatures**")
    medical_record_skin_exam: Optional[MedicalRecordSkinExam] = Field(None, description="**Medical Record Skin Exam**")
    medical_record_studies: Optional[MedicalRecordStudies] = Field(None, description="**Medical Record Studies**")
    medical_record_surgerys: Optional[MedicalRecordSurgerys] = Field(None, description="**Medical Record Surgerys**")
    medical_record_ddjj: Optional[MedicalRecordDdjj] = Field(None, description="**Medical Record DDJJ**")
    medical_record_cuestionario_riesgos: Optional[MedicalRecordCuestionarioRiesgos] = Field(None, description="**Medical Record Cuestionario Riesgos**")
    medical_record_neuro_medical_exam: Optional[MedicalRecordNeuroMedicalExam] = Field(None, description="**Medical Record Neuro Medical Exam**")
    medical_record_oftalmologico_medical_exam: Optional[MedicalRecordOftalmologicoMedicalExam] = Field(None, description="**Medical Record Oftalmologico Medical Exam**")
