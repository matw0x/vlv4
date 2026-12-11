-- Практическая работа №3. Логическая модель реляционной БД «Учебный процесс кафедры»
-- Запуск: docker exec -i postgres psql -U admin -d university -v ON_ERROR_STOP=1 < schema.sql

BEGIN;

-- Университет: Учебные заведения (вершина иерархии).
CREATE TABLE universities (
    id serial PRIMARY KEY,
    name varchar(300) NOT NULL,
    short_name varchar(30) NOT NULL UNIQUE,
    city varchar(100) NOT NULL
);
COMMENT ON TABLE universities IS 'Учебные заведения (вершина иерархии).';
COMMENT ON COLUMN universities.id IS 'Идентификатор университета';
COMMENT ON COLUMN universities.name IS 'Полное наименование';
COMMENT ON COLUMN universities.short_name IS 'Сокращённое наименование';
COMMENT ON COLUMN universities.city IS 'Город';

-- Институт: Институты (факультеты) университета.
CREATE TABLE institutes (
    id serial PRIMARY KEY,
    university_id integer NOT NULL,
    name varchar(200) NOT NULL,
    short_name varchar(20) NOT NULL,
    FOREIGN KEY (university_id) REFERENCES universities (id),
    UNIQUE (university_id, short_name)
);
COMMENT ON TABLE institutes IS 'Институты (факультеты) университета.';
COMMENT ON COLUMN institutes.id IS 'Идентификатор института';
COMMENT ON COLUMN institutes.university_id IS 'Университет';
COMMENT ON COLUMN institutes.name IS 'Наименование института';
COMMENT ON COLUMN institutes.short_name IS 'Сокращённое наименование';

-- Кафедра: Кафедры института.
CREATE TABLE departments (
    id serial PRIMARY KEY,
    institute_id integer NOT NULL,
    code varchar(10) NOT NULL,
    name varchar(200) NOT NULL,
    FOREIGN KEY (institute_id) REFERENCES institutes (id),
    UNIQUE (institute_id, code)
);
COMMENT ON TABLE departments IS 'Кафедры института.';
COMMENT ON COLUMN departments.id IS 'Идентификатор кафедры';
COMMENT ON COLUMN departments.institute_id IS 'Институт';
COMMENT ON COLUMN departments.code IS 'Краткий код кафедры';
COMMENT ON COLUMN departments.name IS 'Наименование кафедры';

-- Специальность: Справочник направлений подготовки (общий для всех университетов).
CREATE TABLE specialties (
    id serial PRIMARY KEY,
    code varchar(10) NOT NULL UNIQUE,
    name varchar(200) NOT NULL
);
COMMENT ON TABLE specialties IS 'Справочник направлений подготовки (общий для всех университетов).';
COMMENT ON COLUMN specialties.id IS 'Идентификатор';
COMMENT ON COLUMN specialties.code IS 'Код направления (например, 09.03.01)';
COMMENT ON COLUMN specialties.name IS 'Наименование направления';

-- Специальность кафедры: Связь «многие-ко-многим»: кафедра реализует несколько специальностей, специальность реализуется многими кафедрами разных университетов.
CREATE TABLE department_specialties (
    department_id integer NOT NULL,
    specialty_id integer NOT NULL,
    is_graduating boolean NOT NULL DEFAULT true,
    FOREIGN KEY (department_id) REFERENCES departments (id),
    FOREIGN KEY (specialty_id) REFERENCES specialties (id),
    PRIMARY KEY (department_id, specialty_id)
);
COMMENT ON TABLE department_specialties IS 'Связь «многие-ко-многим»: кафедра реализует несколько специальностей, специальность реализуется многими кафедрами разных университетов.';
COMMENT ON COLUMN department_specialties.department_id IS 'Кафедра';
COMMENT ON COLUMN department_specialties.specialty_id IS 'Специальность';
COMMENT ON COLUMN department_specialties.is_graduating IS 'Признак выпускающей кафедры по специальности';

-- Учебная группа: Группы студентов, обучающихся по специальности на конкретной кафедре.
CREATE TABLE study_groups (
    id serial PRIMARY KEY,
    department_id integer NOT NULL,
    specialty_id integer NOT NULL,
    code varchar(20) NOT NULL UNIQUE,
    admission_year smallint NOT NULL,
    FOREIGN KEY (department_id, specialty_id) REFERENCES department_specialties (department_id, specialty_id)
);
COMMENT ON TABLE study_groups IS 'Группы студентов, обучающихся по специальности на конкретной кафедре.';
COMMENT ON COLUMN study_groups.id IS 'Идентификатор';
COMMENT ON COLUMN study_groups.department_id IS 'Кафедра (часть составного FK)';
COMMENT ON COLUMN study_groups.specialty_id IS 'Специальность (часть составного FK)';
COMMENT ON COLUMN study_groups.code IS 'Шифр группы (например, ИВТ-21)';
COMMENT ON COLUMN study_groups.admission_year IS 'Год набора';

-- Студент: Студенты; естественный ключ - номер зачётной книжки.
CREATE TABLE students (
    record_book varchar(10) PRIMARY KEY,
    group_id integer NOT NULL,
    last_name varchar(50) NOT NULL,
    first_name varchar(50) NOT NULL,
    middle_name varchar(50),
    birth_date date,
    email varchar(100) UNIQUE,
    FOREIGN KEY (group_id) REFERENCES study_groups (id)
);
COMMENT ON TABLE students IS 'Студенты; естественный ключ - номер зачётной книжки.';
COMMENT ON COLUMN students.record_book IS 'Номер зачётной книжки';
COMMENT ON COLUMN students.group_id IS 'Учебная группа';
COMMENT ON COLUMN students.last_name IS 'Фамилия';
COMMENT ON COLUMN students.first_name IS 'Имя';
COMMENT ON COLUMN students.middle_name IS 'Отчество';
COMMENT ON COLUMN students.birth_date IS 'Дата рождения';
COMMENT ON COLUMN students.email IS 'Электронная почта';

-- Курс: Дисциплины, которые ведёт кафедра, с привязкой к семестру обучения.
CREATE TABLE courses (
    id serial PRIMARY KEY,
    department_id integer NOT NULL,
    code varchar(20) NOT NULL UNIQUE,
    name varchar(200) NOT NULL,
    description text,
    semester smallint NOT NULL,
    study_year smallint GENERATED ALWAYS AS ((semester + 1) / 2) STORED,
    is_special_discipline boolean NOT NULL DEFAULT false,
    FOREIGN KEY (department_id) REFERENCES departments (id),
    CHECK (semester BETWEEN 1 AND 12)
);
COMMENT ON TABLE courses IS 'Дисциплины, которые ведёт кафедра, с привязкой к семестру обучения.';
COMMENT ON COLUMN courses.id IS 'Идентификатор';
COMMENT ON COLUMN courses.department_id IS 'Кафедра, ведущая курс';
COMMENT ON COLUMN courses.code IS 'Код дисциплины';
COMMENT ON COLUMN courses.name IS 'Наименование';
COMMENT ON COLUMN courses.description IS 'Описание курса';
COMMENT ON COLUMN courses.semester IS 'Семестр обучения (1-12)';
COMMENT ON COLUMN courses.study_year IS 'Год (курс) обучения, вычисляется';
COMMENT ON COLUMN courses.is_special_discipline IS 'Признак специальной дисциплины кафедры';

-- Занятие программы: Лекции и практические занятия курса (вид занятия - атрибут lesson_type).
CREATE TABLE lessons (
    id serial PRIMARY KEY,
    course_id integer NOT NULL,
    lesson_type varchar(10) NOT NULL,
    number smallint NOT NULL,
    topic varchar(300) NOT NULL,
    content text,
    tech_requirements text,
    FOREIGN KEY (course_id) REFERENCES courses (id),
    UNIQUE (course_id, lesson_type, number),
    CHECK (lesson_type IN ('лекция','практика'))
);
COMMENT ON TABLE lessons IS 'Лекции и практические занятия курса (вид занятия - атрибут lesson_type).';
COMMENT ON COLUMN lessons.id IS 'Идентификатор';
COMMENT ON COLUMN lessons.course_id IS 'Курс';
COMMENT ON COLUMN lessons.lesson_type IS 'Вид занятия (лекция, практика)';
COMMENT ON COLUMN lessons.number IS 'Порядковый номер в программе';
COMMENT ON COLUMN lessons.topic IS 'Тема занятия';
COMMENT ON COLUMN lessons.content IS 'Содержание занятия';
COMMENT ON COLUMN lessons.tech_requirements IS 'Требования к техническим средствам';

-- Расписание: Проведённое занятие группы в дату и аудитории.
CREATE TABLE schedule (
    id bigserial PRIMARY KEY,
    group_id integer NOT NULL,
    lesson_id integer NOT NULL,
    session_date date NOT NULL,
    room varchar(20),
    FOREIGN KEY (group_id) REFERENCES study_groups (id),
    FOREIGN KEY (lesson_id) REFERENCES lessons (id)
);
COMMENT ON TABLE schedule IS 'Проведённое занятие группы в дату и аудитории.';
COMMENT ON COLUMN schedule.id IS 'Идентификатор';
COMMENT ON COLUMN schedule.group_id IS 'Учебная группа';
COMMENT ON COLUMN schedule.lesson_id IS 'Занятие программы курса';
COMMENT ON COLUMN schedule.session_date IS 'Дата занятия';
COMMENT ON COLUMN schedule.room IS 'Аудитория';

-- Посещение: Отметки посещения; секционирована по семестрам (LIST по term).
CREATE TABLE attendance (
    schedule_id bigint NOT NULL,
    record_book varchar(10) NOT NULL,
    term varchar(6) NOT NULL,
    attended boolean NOT NULL,
    FOREIGN KEY (schedule_id) REFERENCES schedule (id),
    FOREIGN KEY (record_book) REFERENCES students (record_book),
    PRIMARY KEY (schedule_id, record_book, term),
    CHECK (term ~ '^[0-9]{4}-[12]$')
) PARTITION BY LIST (term);
COMMENT ON TABLE attendance IS 'Отметки посещения; секционирована по семестрам (LIST по term).';
COMMENT ON COLUMN attendance.schedule_id IS 'Занятие по расписанию';
COMMENT ON COLUMN attendance.record_book IS 'Студент';
COMMENT ON COLUMN attendance.term IS 'Семестр: «ГГГГ-1» осенний, «ГГГГ-2» весенний учебного года ГГГГ/ГГГГ+1 - ключ секционирования';
COMMENT ON COLUMN attendance.attended IS 'Признак присутствия';

-- Секции таблицы attendance по семестрам: учебные годы 2024/2025 - 2027/2028 + секция по умолчанию
DO $$
DECLARE y int; n int;
BEGIN
    FOR y IN 2024..2027 LOOP
        FOR n IN 1..2 LOOP
            EXECUTE format('CREATE TABLE attendance_%s_%s PARTITION OF attendance FOR VALUES IN (%L)', y, n, y || '-' || n);
        END LOOP;
    END LOOP;
END $$;
CREATE TABLE attendance_default PARTITION OF attendance DEFAULT;

-- Индексы под аналитические выборки лабораторных работ
CREATE INDEX idx_department_specialties_spec ON department_specialties (specialty_id);
CREATE INDEX idx_study_groups_dep_spec ON study_groups (department_id, specialty_id);
CREATE INDEX idx_students_group ON students (group_id);
CREATE INDEX idx_courses_department ON courses (department_id);
CREATE INDEX idx_lessons_course ON lessons (course_id);
CREATE INDEX idx_schedule_group_date ON schedule (group_id, session_date);
CREATE INDEX idx_schedule_lesson ON schedule (lesson_id);
CREATE INDEX idx_attendance_student ON attendance (record_book);

COMMIT;
