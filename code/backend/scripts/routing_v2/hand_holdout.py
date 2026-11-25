"""Hand-written items of routing_v2_holdout: 10 per (language, category, difficulty) cell.

Written before any model saw routing_v2_dev or routing_v2_holdout. Same rules as hand_dev.py:
numbers come from `calc`/`num`, Korean items are separate writing, not translations.
"""

from scripts.routing_v2.common import Cell, Raw, calc, choice, contains, exact, num
from scripts.routing_v2.generators import python_item

YN_EN = ("yes", "no")
YN_KO = ("예", "아니오")
SENT_EN = ("positive", "negative")
SENT_KO = ("긍정", "부정")

HAND: dict[Cell, list[Raw]] = {}

# ------------------------------------------------------------------------------ factual

HAND[("en", "factual", "easy")] = [
    contains("Which planet is known for its prominent rings? Answer with one word.", "saturn"),
    num("How many days are there in a leap year? Answer with only the number.", 366),
    contains("What is the largest mammal in the world? Answer with the animal's name.", "whale"),
    num("How many players does one soccer team have on the field, including the goalkeeper? Answer with only the number.", 11),
    contains("Which metal is liquid at room temperature? Answer with one word.", "mercury"),
    contains("What color do you get by mixing blue and yellow? Answer with one word.", "green"),
    contains("Which country is famous for the pyramids of Giza? Answer with one word.", "egypt"),
    contains("What is the tallest animal in the world? Answer with one word.", "giraffe"),
    contains("Which part of a plant takes in water from the soil? Answer with one word.", "root"),
    contains("What is the name of the force that pulls objects toward the Earth? Answer with one word.", "gravity"),
]  # fmt: skip

HAND[("en", "factual", "hard")] = [
    contains("Who developed the polio vaccine that was first widely used in the 1950s? Answer with the family name only.", "salk"),
    num("In which year did the Titanic sink? Answer with only the year.", 1912),
    contains("Which empire was ruled by Julius Caesar's adopted heir Augustus? Answer with one word.", "roman"),
    contains("What is the capital of the country where the ancient city of Petra is located? Answer with the city name only.", "amman"),
    contains("Which physicist is credited with discovering the electron in 1897? Answer with the family name only.", "thomson"),
    contains("Who wrote the novel 'Don Quixote'? Answer with the family name only.", "cervantes"),
    contains("Who is traditionally credited with writing the epic poem 'The Odyssey'? Answer with one word.", "homer"),
    contains("Which element is named after the Greek word for the sun and is the second most abundant element in the universe? Answer with one word.", "helium"),
    contains("What is the longest river in South America? Answer with one word.", "amazon"),
    contains("Which language has the most native speakers in the world? Answer with one word.", "mandarin", "chinese"),
]  # fmt: skip

HAND[("ko", "factual", "easy")] = [
    contains("독도는 어느 바다에 있나요? 바다 이름만 답하세요.", "동해"),
    contains("태양계에서 고리가 가장 뚜렷한 행성은 무엇인가요? 행성 이름만 답하세요.", "토성"),
    num("윤년에는 1년이 며칠인가요? 숫자만 답하세요.", 366),
    contains("물이 끓어서 기체가 된 것을 무엇이라고 하나요? 한 단어로만 답하세요.", "수증기"),
    contains("세계에서 가장 높은 산은 무엇인가요? 산 이름만 답하세요.", "에베레스트"),
    contains("김장 김치의 주재료가 되는 채소는 무엇인가요? 한 단어로만 답하세요.", "배추"),
    contains("무지개 색 중 빨강, 주황, 노랑 다음에 오는 색은 무엇인가요? 색 이름만 답하세요.", "초록"),
    contains("우리나라 전통 옷의 이름은 무엇인가요? 한 단어로만 답하세요.", "한복"),
    contains("단풍이 들고 낙엽이 지는 계절은 언제인가요? 한 단어로만 답하세요.", "가을"),
    contains("햇빛을 받아 식물이 양분을 만드는 과정을 무엇이라고 하나요? 한 단어로만 답하세요.", "광합성"),
]  # fmt: skip

HAND[("ko", "factual", "hard")] = [
    num("임진왜란이 시작된 해는 몇 년인가요? 연도만 숫자로 답하세요.", 1592),
    contains("고구려를 세운 인물은 누구인가요? 이름만 답하세요.", "주몽", "동명성왕"),
    contains("발해를 세운 인물은 누구인가요? 이름만 답하세요.", "대조영"),
    contains("조선 시대에 '목민심서'를 쓴 실학자는 누구인가요? 이름만 답하세요.", "정약용"),
    contains("청해진을 설치해 해상 무역을 이끈 신라의 인물은 누구인가요? 이름만 답하세요.", "장보고"),
    contains("대하소설 '토지'를 쓴 소설가는 누구인가요? 이름만 답하세요.", "박경리"),
    contains("노벨 평화상을 받은 대한민국의 대통령은 누구인가요? 이름만 답하세요.", "김대중"),
    contains("대륙이동설을 처음 주장한 독일의 과학자는 누구인가요? 성만 답하세요.", "베게너", "wegener"),
    contains("수도가 오타와인 나라는 어디인가요? 나라 이름만 답하세요.", "캐나다"),
    contains("물을 전기분해할 때 음극에서 나오는 기체는 무엇인가요? 기체 이름만 답하세요.", "수소"),
]  # fmt: skip

# ----------------------------------------------------------------------------- transform

HAND[("en", "transform", "easy")] = [
    contains("Translate to Spanish: 'Good night'. Answer with only the translation.", "buenas noches"),
    contains("Translate to French: 'Please'. Answer with only the translation.", "plaît", "plait"),
    exact("Write the plural of 'baby'. Answer with one word.", "babies"),
    exact("Write the past tense of 'go'. Answer with one word.", "went"),
    exact("Write the opposite of 'up'. Answer with one word.", "down"),
    exact("Correct the spelling of 'untill'. Answer with only the corrected word.", "until"),
    exact("Correct the spelling of 'tommorow'. Answer with only the corrected word.", "tomorrow"),
    num("Write the Roman numeral 'XIV' as a number. Answer with only the number.", 14),
    exact("Write the plural of 'tooth'. Answer with one word.", "teeth"),
    exact("Write the past tense of 'eat'. Answer with one word.", "ate"),
]  # fmt: skip

HAND[("en", "transform", "hard")] = [
    contains("Rewrite in the passive voice: 'The company launched a new product.' Answer with only the sentence.", "was launched by the company"),
    contains("Rewrite in the past tense: 'They swim in the lake and sing songs.' Answer with only the sentence.", "swam in the lake and sang songs"),
    contains("Rewrite in the future tense: 'I cook dinner for my family.' Answer with only the sentence.", "will cook dinner"),
    contains("Translate to Spanish: 'The children are playing in the garden.' Answer with only the translation.", "jardín", "jardin"),
    contains("Translate to French: 'I do not understand the question.' Answer with only the translation.", "comprends pas"),
    contains("Translate to German: 'The book is on the table.' Answer with only the translation.", "tisch"),
    contains("Convert to indirect speech: 'She said, \"I will call you tomorrow.\"' Answer with only the sentence.", "would call"),
    exact("Write the past participle of 'to speak'. Answer with one word.", "spoken"),
    exact("Write the noun form of the verb 'to decide'. Answer with one word.", "decision"),
    contains("Rewrite the sentence in the negative: 'She has finished her homework.' Answer with only the sentence.", "has not finished", "hasn't finished", "hasn’t finished"),
]  # fmt: skip

HAND[("ko", "transform", "easy")] = [
    contains("'바다'를 영어로 번역하세요. 단어만 답하세요.", "sea", "ocean"),
    contains("'책상'을 영어로 번역하세요. 단어만 답하세요.", "desk", "table"),
    contains("다음 문장을 영어로 번역하세요: '나는 사과를 좋아합니다.' 번역만 답하세요.", "like", "love"),
    contains("'teacher'를 한국어로 번역하세요. 단어만 답하세요.", "선생"),
    contains("'rainbow'를 한국어로 번역하세요. 단어만 답하세요.", "무지개"),
    contains("맞춤법이 틀린 부분을 고쳐 쓰세요: '오랫만에 친구를 만났다.' 고친 문장만 답하세요.", "오랜만"),
    contains("맞춤법이 틀린 부분을 고쳐 쓰세요: '몇일 동안 비가 왔다.' 고친 문장만 답하세요.", "며칠"),
    contains("맞춤법이 틀린 부분을 고쳐 쓰세요: '내일 뵈요.' 고친 문장만 답하세요.", "봬요"),
    exact("'HELLO'를 소문자로 바꿔 쓰세요. 결과만 답하세요.", "hello"),
    contains("다음 문장을 부정문으로 바꾸세요: '동생은 학교에 간다.' 바꾼 문장만 답하세요.", "가지 않", "안 간"),
]  # fmt: skip

HAND[("ko", "transform", "hard")] = [
    contains("다음 문장을 피동 표현으로 바꿔 쓰세요: '경찰이 범인을 붙잡았다.' 바꾼 문장만 답하세요.", "붙잡혔다"),
    contains("다음 문장을 과거형으로 바꿔 쓰세요: '나는 오늘 아침에 일어나서 세수를 한다.' 바꾼 문장만 답하세요.", "일어났", "했다"),
    contains("다음 문장을 영어로 번역하세요: '그녀는 매일 아침 커피를 마시지만 차는 마시지 않습니다.' 번역만 답하세요.", "tea"),
    contains("다음 문장을 영어로 번역하세요: '만약 내일 눈이 오면 우리는 집에 있을 것입니다.' 번역만 답하세요.", "snow"),
    contains("다음 문장을 일본어로 번역하세요: '물 한 잔 주세요.' 번역만 답하세요.", "水"),
    contains("다음 영어 문장을 한국어로 번역하세요: 'The store will open at nine tomorrow.' 번역만 답하세요.", "아홉", "9시"),
    contains('다음 문장을 간접 인용으로 바꿔 쓰세요: 지수가 "나는 도서관에 갈 거야."라고 말했다. 바꾼 문장만 답하세요.', "가겠다고", "갈 거라고", "갈 것이라고"),
    contains("다음 문장의 높임 표현을 바르게 고치세요: '선생님이 우리에게 책을 줬다.' 고친 문장만 답하세요.", "주셨"),
    exact("다음 영어 형용사의 최상급을 쓰세요: 'big'. 한 단어로만 답하세요.", "biggest"),
    num("'오백육십칠'을 아라비아 숫자로 쓰세요. 숫자만 답하세요.", 567),
]  # fmt: skip

# --------------------------------------------------------------------------------- math

HAND[("en", "math", "easy")] = [
    calc("Lena has 18 stickers and gives 7 away. How many does she have left? Answer with only the number.", "18 - 7"),
    calc("A box holds 8 eggs. How many eggs are in 7 boxes? Answer with only the number.", "8 * 7"),
    calc("What is 500 plus 275? Answer with only the number.", "500 + 275"),
    calc("A pizza is cut into 12 slices and 4 friends share it equally. How many slices does each friend get? Answer with only the number.", "12 / 4"),
    calc("What is a quarter of 80? Answer with only the number.", "80 / 4"),
    calc("What is 6 + 3 × 4? Answer with only the number.", "6 + 3 * 4"),
    calc("A bus has 40 seats and 27 are taken. How many seats are free? Answer with only the number.", "40 - 27"),
    calc("How many minutes are in 2 hours? Answer with only the number.", "2 * 60"),
    calc("What is 25% of 120? Answer with only the number.", "120 * 25 / 100"),
    calc("What is the cube of 3? Answer with only the number.", "3 ** 3"),
]  # fmt: skip

HAND[("en", "math", "hard")] = [
    calc("A tap fills a bucket of 24 liters in 6 minutes. At the same rate, how many minutes does it take to fill 60 liters? Answer with only the number.", "60 * 6 / 24"),
    calc("The average of four numbers is 15. Three of them are 12, 14 and 20. What is the fourth number? Answer with only the number.", "15 * 4 - (12 + 14 + 20)"),
    calc("A class has 30 students and 60% of them are girls. How many boys are in the class? Answer with only the number.", "30 - 30 * 60 / 100"),
    calc("A car travels 150 km in 2 hours and 30 minutes. What is its average speed in km/h? Answer with only the number.", "150 / 2.5"),
    calc("Ben is twice as old as his sister. In 6 years, the sum of their ages will be 33. How old is his sister now? Answer with only the number.", "(33 - 12) / 3"),
    calc("A price rises by 10% to $55. What was the price before the rise, in dollars? Answer with only the number.", "55 * 100 / 110"),
    calc("What is the sum of the first 10 odd numbers? Answer with only the number.", "10 * 10"),
    calc("A square garden has an area of 144 square meters. How many meters of fence are needed to go around it? Answer with only the number.", "4 * 12"),
    calc("Three pens and two notebooks cost $13. One pen costs $1. How much does one notebook cost in dollars? Answer with only the number.", "(13 - 3 * 1) / 2"),
    calc("A fruit seller sells 40% of 250 apples in the morning and half of the rest in the afternoon. How many apples are left? Answer with only the number.", "(250 - 250 * 40 / 100) / 2"),
]  # fmt: skip

HAND[("ko", "math", "easy")] = [
    calc("초콜릿이 20개 있었는데 6개를 먹었습니다. 남은 초콜릿은 몇 개인가요? 숫자만 답하세요.", "20 - 6"),
    calc("한 봉지에 사탕이 9개씩 들어 있습니다. 5봉지에는 사탕이 모두 몇 개인가요? 숫자만 답하세요.", "9 * 5"),
    calc("350 더하기 275는 얼마인가요? 숫자만 답하세요.", "350 + 275"),
    calc("케이크 한 판을 8조각으로 잘라 4명이 똑같이 나누면 한 명이 몇 조각씩 먹나요? 숫자만 답하세요.", "8 / 4"),
    calc("60의 3분의 1은 얼마인가요? 숫자만 답하세요.", "60 / 3"),
    calc("4 + 2 × 7은 얼마인가요? 숫자만 답하세요.", "4 + 2 * 7"),
    calc("버스에 좌석이 45개 있고 그중 29개가 찼습니다. 빈 좌석은 몇 개인가요? 숫자만 답하세요.", "45 - 29"),
    calc("3시간은 몇 분인가요? 숫자만 답하세요.", "3 * 60"),
    calc("80의 25%는 얼마인가요? 숫자만 답하세요.", "80 * 25 / 100"),
    calc("5의 세제곱은 얼마인가요? 숫자만 답하세요.", "5 ** 3"),
]  # fmt: skip

HAND[("ko", "math", "hard")] = [
    calc("수도꼭지에서 물이 5분 동안 20리터 나옵니다. 같은 속도로 72리터를 받으려면 몇 분이 걸리나요? 숫자만 답하세요.", "72 * 5 / 20"),
    calc("네 수의 평균이 20입니다. 그중 세 수가 15, 18, 27일 때 나머지 한 수는 얼마인가요? 숫자만 답하세요.", "20 * 4 - (15 + 18 + 27)"),
    calc("반 학생 40명 중 35%가 안경을 썼습니다. 안경을 쓰지 않은 학생은 몇 명인가요? 숫자만 답하세요.", "40 - 40 * 35 / 100"),
    calc("자동차가 180km를 2시간 30분 동안 달렸습니다. 평균 속력은 시속 몇 km인가요? 숫자만 답하세요.", "180 / 2.5"),
    calc("형은 동생의 3배 나이입니다. 4년 뒤 두 사람의 나이의 합은 40살입니다. 동생은 지금 몇 살인가요? 숫자만 답하세요.", "(40 - 8) / 4"),
    calc("어떤 물건의 값이 20% 올라서 3,600원이 되었습니다. 오르기 전 값은 얼마인가요? 숫자만 답하세요.", "3600 * 100 / 120"),
    calc("처음 20개의 짝수를 모두 더하면 얼마인가요? 첫 번째 짝수는 2입니다. 숫자만 답하세요.", "20 * 21"),
    calc("넓이가 169제곱미터인 정사각형 모양 밭의 둘레는 몇 미터인가요? 숫자만 답하세요.", "4 * 13"),
    calc("볼펜 4자루와 공책 3권의 값이 합쳐서 9,000원이고 볼펜 한 자루는 600원입니다. 공책 한 권은 몇 원인가요? 숫자만 답하세요.", "(9000 - 4 * 600) / 3"),
    calc("귤 300개 중 오전에 40%를 팔고 남은 것의 절반을 오후에 팔았습니다. 남은 귤은 몇 개인가요? 숫자만 답하세요.", "(300 - 300 * 40 / 100) / 2"),
]  # fmt: skip

# ------------------------------------------------------------------------------ classify

HAND[("en", "classify", "easy")] = [
    choice("Classify the sentiment as positive or negative: 'The concert was amazing and the crowd was full of energy.' Answer with one word.", "positive", SENT_EN),
    choice("Classify the sentiment as positive or negative: 'The soup was bland and the portions were tiny.' Answer with one word.", "negative", SENT_EN),
    choice("Which topic fits best: health, technology, or travel? 'The new smartphone has a faster processor and a better camera.' Answer with one word.", "technology", ("health", "technology", "travel")),
    choice("Which topic fits best: health, technology, or travel? 'We spent a week exploring small villages along the coast of Portugal.' Answer with one word.", "travel", ("health", "technology", "travel")),
    choice("Which topic fits best: health, technology, or travel? 'Doctors recommend at least thirty minutes of exercise every day.' Answer with one word.", "health", ("health", "technology", "travel")),
    choice("Is this message spam or legitimate? 'WINNER!!! Claim your free gift card now by sending your bank details.' Answer 'spam' or 'legitimate'.", "spam", ("spam", "legitimate")),
    choice("Is this message spam or legitimate? 'Your package will arrive between 2 pm and 4 pm today.' Answer 'spam' or 'legitimate'.", "legitimate", ("spam", "legitimate")),
    choice("Is the following sentence a question or a statement? 'Where did you park the car?' Answer with one word.", "question", ("question", "statement")),
    choice("Is a spider an insect or an arachnid? Answer with one word.", "arachnid", ("insect", "arachnid")),
    choice("Does this sentence describe the past or the future? 'Yesterday we painted the fence.' Answer 'past' or 'future'.", "past", ("past", "future")),
]  # fmt: skip

HAND[("en", "classify", "hard")] = [
    choice("Classify the sentiment as positive or negative: 'Great, my flight is delayed for the third time. I really enjoy sleeping at the airport.' Answer with one word.", "negative", SENT_EN),
    choice("Classify the sentiment as positive or negative: 'Wow, another software update that breaks everything. Thanks a lot.' Answer with one word.", "negative", SENT_EN),
    choice("Classify the sentiment as positive or negative: 'The queue was long, but the food was fresh and the chef even came to say hello, so I left very happy.' Answer with one word.", "positive", SENT_EN),
    choice("Premise: 'No student in the class passed the exam.' Statement: 'Several students in the class passed the exam.' Does the statement contradict the premise? Answer 'yes' or 'no'.", "yes", YN_EN),
    choice("Premise: 'Maria owns a dog and a cat.' Statement: 'Maria owns at least one pet.' Does the statement contradict the premise? Answer 'yes' or 'no'.", "no", YN_EN),
    choice("In 'The pitcher poured water into the glass.', does 'pitcher' mean a baseball player or a jug? Answer 'player' or 'jug'.", "jug", ("player", "jug")),
    choice("Which word does not belong with the others: oak, maple, tulip, pine? Answer with one word.", "tulip", ("oak", "maple", "tulip", "pine")),
    choice("Is the following sentence grammatically correct? 'He have two brothers and a sister.' Answer 'yes' or 'no'.", "no", YN_EN),
    choice("If every square is a rectangle, is every rectangle a square? Answer 'yes' or 'no'.", "no", YN_EN),
    choice("Is the following a fact or an opinion? 'The Pacific is the largest ocean on Earth.' Answer 'fact' or 'opinion'.", "fact", ("fact", "opinion")),
]  # fmt: skip

HAND[("ko", "classify", "easy")] = [
    choice("다음 후기의 감정을 '긍정' 또는 '부정'으로 분류하세요: '공연이 정말 멋있었고 관객들도 열정적이었어요.' 한 단어로만 답하세요.", "긍정", SENT_KO),
    choice("다음 후기의 감정을 '긍정' 또는 '부정'으로 분류하세요: '국은 싱겁고 양도 너무 적었어요.' 한 단어로만 답하세요.", "부정", SENT_KO),
    choice("다음 문장의 분야를 '기술', '여행', '건강' 중에서 고르세요: '새 스마트폰은 처리 속도가 빨라지고 카메라가 좋아졌다.' 한 단어로만 답하세요.", "기술", ("기술", "여행", "건강")),
    choice("다음 문장의 분야를 '기술', '여행', '건강' 중에서 고르세요: '우리는 일주일 동안 해안가의 작은 마을들을 여행했다.' 한 단어로만 답하세요.", "여행", ("기술", "여행", "건강")),
    choice("다음 문장의 분야를 '기술', '여행', '건강' 중에서 고르세요: '의사들은 하루 삼십 분 이상 운동하라고 권한다.' 한 단어로만 답하세요.", "건강", ("기술", "여행", "건강")),
    choice("다음 문자가 '스팸'인지 '정상'인지 답하세요: '당첨!!! 무료 상품권을 받으려면 지금 계좌 정보를 보내세요.' 한 단어로만 답하세요.", "스팸", ("스팸", "정상")),
    choice("다음 문자가 '스팸'인지 '정상'인지 답하세요: '택배가 오늘 오후 2시에서 4시 사이에 도착할 예정입니다.' 한 단어로만 답하세요.", "정상", ("스팸", "정상")),
    choice("다음 문장은 '질문'인가요, '평서문'인가요? '차를 어디에 주차했어?' 한 단어로만 답하세요.", "질문", ("질문", "평서문")),
    choice("거미는 '곤충'인가요, '거미류'인가요? 한 단어로만 답하세요.", "거미류", ("곤충", "거미류")),
    choice("다음 문장이 나타내는 시점을 '과거' 또는 '미래'로 답하세요: '어제 우리는 울타리에 페인트를 칠했다.' 한 단어로만 답하세요.", "과거", ("과거", "미래")),
]  # fmt: skip

HAND[("ko", "classify", "hard")] = [
    choice("다음 문장의 감정을 '긍정' 또는 '부정'으로 분류하세요: '비행기가 또 세 시간이나 연착됐네. 공항에서 자는 걸 정말 좋아하나 봐.' 한 단어로만 답하세요.", "부정", SENT_KO),
    choice("다음 문장의 감정을 '긍정' 또는 '부정'으로 분류하세요: '업데이트했더니 다 고장 났네. 정말 고마워서 눈물이 난다.' 한 단어로만 답하세요.", "부정", SENT_KO),
    choice("다음 후기의 감정을 '긍정' 또는 '부정'으로 분류하세요: '줄은 길었지만 음식이 신선했고 주방장이 직접 인사까지 해 줘서 기분 좋게 나왔어요.' 한 단어로만 답하세요.", "긍정", SENT_KO),
    choice("전제: '반 학생 중 아무도 시험에 합격하지 못했다.' 진술: '반 학생 몇 명이 시험에 합격했다.' 진술이 전제와 모순되나요? '예' 또는 '아니오'로만 답하세요.", ("예", "네"), YN_KO),
    choice("전제: '마리아는 개와 고양이를 키운다.' 진술: '마리아는 반려동물을 한 마리 이상 키운다.' 진술이 전제와 모순되나요? '예' 또는 '아니오'로만 답하세요.", ("아니오", "아니요"), YN_KO),
    choice("'눈이 많이 내려서 길이 미끄럽다.'에서 '눈'은 '신체'를 뜻하나요, '기상'을 뜻하나요? 한 단어로만 답하세요.", "기상", ("신체", "기상")),
    choice("다음 중 나머지와 종류가 다른 하나는 무엇인가요: 참나무, 단풍나무, 튤립, 소나무? 한 단어로만 답하세요.", "튤립", ("참나무", "단풍나무", "튤립", "소나무")),
    choice("다음 문장의 맞춤법이 맞나요? '이따가 도서관에서 만나자.' '예' 또는 '아니오'로만 답하세요.", ("예", "네"), YN_KO),
    choice("모든 정사각형이 직사각형이라면, 모든 직사각형도 정사각형인가요? '예' 또는 '아니오'로만 답하세요.", ("아니오", "아니요"), YN_KO),
    choice("다음 문장은 '사실'인가요, '의견'인가요? '태평양은 지구에서 가장 큰 바다이다.' 한 단어로만 답하세요.", "사실", ("사실", "의견")),
]  # fmt: skip

# ----------------------------------------------------------------------------- reasoning

HAND[("en", "reasoning", "easy")] = [
    choice("All birds have feathers. A robin is a bird. Does a robin have feathers? Answer 'yes' or 'no'.", "yes", YN_EN),
    num("What comes next in the sequence: 3, 6, 9, 12, ? Answer with only the number.", 15),
    contains("What day comes right after Saturday? Answer with one word.", "sunday"),
    choice("Which is lighter: a feather or a brick? Answer 'feather' or 'brick'.", "feather", ("feather", "brick")),
    calc("Today is the 12th of the month. What will the date be in 9 days? Answer with only the number.", "12 + 9"),
    choice("Mia is taller than Noa. Noa is taller than Ola. Who is the shortest? Answer with one name.", "ola", ("mia", "noa", "ola")),
    num("How many months are there in two years? Answer with only the number.", 24),
    choice("If the light is red, cars must stop. The light is red. Must the cars stop? Answer 'yes' or 'no'.", "yes", YN_EN),
    calc("A spider has 8 legs. How many legs do 3 spiders have? Answer with only the number.", "8 * 3"),
    contains("What is the opposite of 'early'? Answer with one word.", "late"),
]  # fmt: skip

HAND[("en", "reasoning", "hard")] = [
    python_item("en", "words = ['a', 'bb', 'ccc']; print(sum(len(w) for w in words))"),
    python_item("en", "print(sum(range(1, 5)) * 2 + 1)"),
    python_item("en", "s = 'level'; print(len(s) + s.count('l'))"),
    python_item("en", "x = [4, 8, 15, 16]; print(x[-1] - x[1])"),
    choice("Four people stand in a line. Dan is somewhere ahead of Eve. Fay is directly behind Eve. Gus is first. Who is third? Answer with one name.", "eve", ("dan", "eve", "fay", "gus")),
    num("A farmer has chickens and cows. Together they have 10 heads and 28 legs. How many cows does the farmer have? Answer with only the number.", 4),
    num("What is the last digit of 7 to the power 4? Answer with only the number.", 1),
    calc("A number is divided by 4 and then 3 is added, giving 11. What is the number? Answer with only the number.", "(11 - 3) * 4"),
    contains("Today is Wednesday. What day of the week was it 10 days ago? Answer with one word.", "sunday"),
    calc("Two trains are 300 km apart and travel toward each other at 60 km/h and 90 km/h. After how many hours do they meet? Answer with only the number.", "300 / (60 + 90)"),
]  # fmt: skip

HAND[("ko", "reasoning", "easy")] = [
    choice("모든 새는 깃털이 있습니다. 참새는 새입니다. 참새는 깃털이 있나요? '예' 또는 '아니오'로만 답하세요.", ("예", "네"), YN_KO),
    num("수열의 다음 수는 무엇인가요: 4, 8, 12, 16, ? 숫자만 답하세요.", 20),
    contains("토요일 바로 다음 날은 무슨 요일인가요? 요일만 답하세요.", "일요일"),
    choice("깃털과 벽돌 중 어느 쪽이 더 가벼운가요? '깃털' 또는 '벽돌'로만 답하세요.", "깃털", ("깃털", "벽돌")),
    calc("오늘이 12일입니다. 9일 뒤는 며칠인가요? 숫자만 답하세요.", "12 + 9"),
    choice("나은은 다온보다 키가 큽니다. 다온은 라희보다 키가 큽니다. 가장 키가 작은 사람은 누구인가요? 이름만 답하세요.", "라희", ("나은", "다온", "라희")),
    num("2년은 몇 개월인가요? 숫자만 답하세요.", 24),
    choice("신호등이 빨간불이면 차는 멈춰야 합니다. 지금 신호등이 빨간불입니다. 차는 멈춰야 하나요? '예' 또는 '아니오'로만 답하세요.", ("예", "네"), YN_KO),
    calc("거미는 다리가 8개입니다. 거미 3마리의 다리는 모두 몇 개인가요? 숫자만 답하세요.", "8 * 3"),
    contains("'일찍'의 반대말은 무엇인가요? 한 단어로만 답하세요.", "늦게"),
]  # fmt: skip

HAND[("ko", "reasoning", "hard")] = [
    python_item("ko", "w = ['x', 'yy', 'zzz']; print(len(w) * 2 + len(w[2]))"),
    python_item("ko", "print(sum(range(2, 7)) - 5)"),
    python_item("ko", "t = 'racecar'; print(t.count('c') * len(t))"),
    python_item("ko", "x = [9, 4, 7, 2]; print(x[0] - x[-1])"),
    choice("네 사람이 줄을 서 있습니다. 도하는 서윤보다 앞에 있고, 은우는 서윤 바로 뒤에 있습니다. 맨 앞에는 하준이 서 있습니다. 세 번째에 서 있는 사람은 누구인가요? 이름만 답하세요.", "서윤", ("하준", "도하", "서윤", "은우")),
    num("닭과 소가 함께 있습니다. 머리는 모두 10개이고 다리는 모두 28개입니다. 소는 몇 마리인가요? 숫자만 답하세요.", 4),
    num("7의 4제곱의 일의 자리 숫자는 무엇인가요? 숫자만 답하세요.", 1),
    calc("어떤 수를 5로 나눈 뒤 2를 더했더니 9가 되었습니다. 어떤 수는 얼마인가요? 숫자만 답하세요.", "(9 - 2) * 5"),
    contains("오늘이 수요일이라면 10일 전은 무슨 요일이었나요? 요일만 답하세요.", "일요일"),
    calc("두 기차가 400km 떨어져 있습니다. 한 기차는 시속 60km, 다른 기차는 시속 40km로 서로 마주 보고 달립니다. 몇 시간 뒤에 만나나요? 숫자만 답하세요.", "400 / (60 + 40)"),
]  # fmt: skip
