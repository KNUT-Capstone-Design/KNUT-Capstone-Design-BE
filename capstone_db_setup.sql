-- Run once in a fresh database named capstone_auth_dev.
-- This file contains demo content only and creates no user accounts.
BEGIN;

CREATE TABLE users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    status text NOT NULL DEFAULT 'active',
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    withdrawn_at timestamptz
);

CREATE TABLE education_cases (
    id uuid PRIMARY KEY,
    category text NOT NULL CHECK (category IN (
        'delivery', 'invitation_obituary', 'public_agency', 'finance',
        'investment', 'impersonation', 'apk_install'
    )),
    title varchar(120) NOT NULL,
    summary varchar(300) NOT NULL,
    example_message text NOT NULL,
    suspicious_points jsonb NOT NULL,
    damage_process jsonb NOT NULL,
    prevention jsonb NOT NULL,
    response_steps jsonb NOT NULL,
    published boolean NOT NULL DEFAULT FALSE,
    sort_order integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX education_cases_public_list_idx
    ON education_cases (published, sort_order, id);
CREATE INDEX education_cases_category_list_idx
    ON education_cases (published, category, sort_order, id);

CREATE TABLE quiz_sets (
    version varchar(64) PRIMARY KEY,
    title varchar(120) NOT NULL,
    published boolean NOT NULL DEFAULT FALSE,
    is_current boolean NOT NULL DEFAULT FALSE,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    published_at timestamptz,
    CHECK (NOT is_current OR published)
);

CREATE UNIQUE INDEX quiz_sets_one_current_idx
    ON quiz_sets (is_current) WHERE is_current;

CREATE TABLE quiz_questions (
    id uuid PRIMARY KEY,
    quiz_version varchar(64) NOT NULL
        REFERENCES quiz_sets (version) ON DELETE RESTRICT,
    position integer NOT NULL CHECK (position BETWEEN 1 AND 10),
    kind text NOT NULL CHECK (kind IN ('multiple_choice', 'ox')),
    prompt text NOT NULL,
    explanation text NOT NULL,
    related_case_id uuid REFERENCES education_cases (id) ON DELETE RESTRICT,
    UNIQUE (quiz_version, position)
);

CREATE TABLE quiz_options (
    id uuid PRIMARY KEY,
    question_id uuid NOT NULL
        REFERENCES quiz_questions (id) ON DELETE RESTRICT,
    position integer NOT NULL CHECK (position >= 1),
    label text NOT NULL,
    is_correct boolean NOT NULL,
    UNIQUE (question_id, position)
);

CREATE UNIQUE INDEX quiz_options_one_correct_idx
    ON quiz_options (question_id) WHERE is_correct;

INSERT INTO education_cases (
    id, category, title, summary, example_message,
    suspicious_points, damage_process, prevention, response_steps, published
) VALUES (
    gen_random_uuid(),
    'delivery',
    '택배 주소 확인을 사칭한 문자',
    '배송이 지연됐다며 링크를 눌러 주소를 다시 입력하게 유도하는 사례',
    '[가상 예시] 주소 오류로 배송이 지연됐습니다. 링크에서 배송지를 확인하세요.',
    '["문자 속 링크를 누르도록 유도함"]',
    '["가짜 페이지로 이동", "개인정보 입력을 유도"]',
    '["택배사 공식 앱에서 배송 상태를 확인"]',
    '["개인정보를 입력했다면 추가 피해가 없는지 확인하고 신고"]',
    TRUE
);

INSERT INTO quiz_sets (version, title)
VALUES ('quiz-v1', '택배 사칭 문자 예방 테스트');

WITH questions (position, prompt, explanation, answer) AS (
    VALUES
        (1, '배송 상태는 택배사 공식 앱에서 확인할 수 있다.',
            '택배사 공식 앱에서 직접 배송 상태를 확인할 수 있습니다.', TRUE),
        (2, '배송이 지연됐다는 문자에 링크가 있으면 바로 눌러야 한다.',
            '문자 속 링크 대신 공식 앱에서 배송 상태를 확인하세요.', FALSE),
        (3, '배송지 재입력을 유도하는 문자 링크는 의심할 필요가 있다.',
            '가짜 배송 조회 페이지로 연결되는 수법일 수 있습니다.', TRUE),
        (4, '택배사 이름이 문자에 적혀 있으면 링크를 믿어도 된다.',
            '문자에 적힌 택배사 이름만으로 발신자를 확인할 수는 없습니다.', FALSE),
        (5, '가짜 배송 조회 페이지는 개인정보 입력을 유도할 수 있다.',
            '이 사례에서는 가짜 페이지로 이동시켜 개인정보 입력을 유도합니다.', TRUE),
        (6, '배송지 주소를 확인해 달라는 내용은 무조건 진짜다.',
            '배송지 확인을 이유로 링크를 누르게 하는 사칭 사례가 있습니다.', FALSE),
        (7, '의심스러운 링크에서 개인정보를 입력했다면 신고를 고려해야 한다.',
            '추가 피해 여부를 확인하고 신고하세요.', TRUE),
        (8, '문자에 배송 지연 이유가 자세히 적혀 있으면 발신자가 확인된 것이다.',
            '문자의 설명만으로 발신자가 실제 택배사인지 확인할 수는 없습니다.', FALSE),
        (9, '이 사례에서 링크 클릭 유도는 의심 포인트 중 하나다.',
            '가짜 페이지로 이동시키기 위해 링크를 누르도록 유도합니다.', TRUE),
        (10, '문자 속 링크를 눌러야만 배송 상태를 확인할 수 있다.',
            '택배사 공식 앱에서도 배송 상태를 직접 확인할 수 있습니다.', FALSE)
),
inserted_questions AS (
    INSERT INTO quiz_questions (id, quiz_version, position, kind, prompt, explanation)
    SELECT gen_random_uuid(), 'quiz-v1', position, 'ox', prompt, explanation
    FROM questions
    RETURNING id, position
)
INSERT INTO quiz_options (id, question_id, position, label, is_correct)
SELECT gen_random_uuid(), q.id, o.position, o.label, o.value = source.answer
FROM inserted_questions q
JOIN questions source ON source.position = q.position
CROSS JOIN (VALUES (1, 'O', TRUE), (2, 'X', FALSE)) AS o(position, label, value);

DO $$
BEGIN
    IF (
        SELECT COUNT(*) FROM quiz_questions WHERE quiz_version = 'quiz-v1'
    ) <> 10 OR EXISTS (
        SELECT 1
        FROM quiz_questions q
        LEFT JOIN quiz_options o ON o.question_id = q.id
        WHERE q.quiz_version = 'quiz-v1'
        GROUP BY q.id
        HAVING COUNT(o.id) <> 2
            OR COUNT(o.id) FILTER (WHERE o.is_correct) <> 1
    ) THEN
        RAISE EXCEPTION 'Expected 10 questions with two options and one correct answer each.';
    END IF;

    UPDATE quiz_sets
    SET published = TRUE, is_current = TRUE, published_at = CURRENT_TIMESTAMP
    WHERE version = 'quiz-v1';
END $$;

COMMIT;

SELECT
    (SELECT COUNT(*) FROM users) AS users,
    (SELECT COUNT(*) FROM education_cases) AS education_cases,
    (SELECT COUNT(*) FROM quiz_sets) AS quiz_sets,
    (SELECT COUNT(*) FROM quiz_questions) AS quiz_questions,
    (SELECT COUNT(*) FROM quiz_options) AS quiz_options;
