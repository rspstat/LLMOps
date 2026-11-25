"""Hand-written items of routing_v2_dev: 15 per (language, category, difficulty) cell.

Numbers come from `calc` (an expression next to the prompt) or `num` (a plain fact), never from a
typed answer string. Korean items are written separately from the English ones, not translated.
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
    num("How many legs does a spider have? Answer with only the number.", 8),
    contains("What is the largest planet in our solar system? Answer with one word.", "jupiter"),
    contains(
        "Which gas do plants take in from the air for photosynthesis? Answer with the name of the gas.",
        "carbon dioxide",
        "co2",
    ),
    contains("What is the hardest natural substance on Earth? Answer with one word.", "diamond"),
    num("How many minutes are there in one hour? Answer with only the number.", 60),
    contains("Who painted the Mona Lisa? Answer with the family name only.", "vinci"),
    contains("Which organ pumps blood around the human body? Answer with one word.", "heart"),
    num(
        "At what temperature in degrees Celsius does water boil at sea level? "
        "Answer with only the number.",
        100,
    ),
    contains("Which is the longest river in Africa? Answer with one word.", "nile"),
    contains("Which language is spoken in Brazil? Answer with one word.", "portuguese"),
    contains("In which country is the Eiffel Tower? Answer with one word.", "france"),
    num("What is the smallest prime number? Answer with only the number.", 2),
    contains("Which animal is often called the king of the jungle? Answer with one word.", "lion"),
    contains("What do bees make from nectar? Answer with one word.", "honey"),
    contains(
        "What is the name of the galaxy that contains our solar system? Answer with the name only.",
        "milky way",
    ),
]

HAND[("en", "factual", "hard")] = [
    contains("Which scientist discovered penicillin? Answer with the family name only.", "fleming"),
    contains(
        "Who was the first person to walk on the Moon? Answer with the family name only.",
        "armstrong",
    ),
    num("In which year did the Berlin Wall fall? Answer with only the year.", 1989),
    contains(
        "What is the capital of the country where the Taj Mahal stands? "
        "Answer with the city name only.",
        "delhi",
    ),
    contains("Which river flows through the city of Baghdad? Answer with one word.", "tigris"),
    contains("Who composed the 'Moonlight Sonata'? Answer with the family name only.", "beethoven"),
    contains(
        "Off the coast of which Australian state does the Great Barrier Reef lie? "
        "Answer with one word.",
        "queensland",
    ),
    contains(
        "Who proposed the uncertainty principle in quantum mechanics? "
        "Answer with the family name only.",
        "heisenberg",
    ),
    contains(
        "Who wrote the novel 'Pride and Prejudice'? Answer with the family name only.", "austen"
    ),
    contains(
        "What is the capital of the country that borders Spain to the west? "
        "Answer with the city name only.",
        "lisbon",
    ),
    contains(
        "Which sea lies between the Italian peninsula and the Balkan peninsula? "
        "Answer with one word.",
        "adriatic",
    ),
    contains("Who painted 'The Starry Night'? Answer with the family name only.", "gogh"),
    contains(
        "Which mountain range is traditionally seen as the border between Europe and Asia "
        "in Russia? Answer with one word.",
        "ural",
    ),
    contains(
        "In which city is the headquarters of the United Nations located? "
        "Answer with the city name only.",
        "new york",
    ),
    contains("Which gas makes up most of Earth's atmosphere? Answer with one word.", "nitrogen"),
]

HAND[("ko", "factual", "easy")] = [
    contains("남한에서 가장 높은 산은 무엇인가요? 산 이름만 답하세요.", "한라산"),
    num(
        "축구 경기에서 한 팀이 경기장에 내보내는 선수는 골키퍼를 포함해 몇 명인가요? 숫자만 답하세요.",
        11,
    ),
    contains("태양계에서 태양과 가장 가까운 행성은 무엇인가요? 행성 이름만 답하세요.", "수성"),
    contains("우리나라 국기의 이름은 무엇인가요? 한 단어로만 답하세요.", "태극기"),
    contains("음력 1월 1일에 쇠는 우리나라 명절은 무엇인가요? 명절 이름만 답하세요.", "설날"),
    contains("지구에서 가장 큰 대륙은 무엇인가요? 대륙 이름만 답하세요.", "아시아"),
    num("거미의 다리는 모두 몇 개인가요? 숫자만 답하세요.", 8),
    num("1기압에서 물이 끓는 온도는 섭씨 몇 도인가요? 숫자만 답하세요.", 100),
    num("무지개의 색은 보통 몇 가지로 말하나요? 숫자만 답하세요.", 7),
    contains("대한민국의 나라꽃은 무엇인가요? 꽃 이름만 답하세요.", "무궁화"),
    contains("서울을 가로질러 흐르는 큰 강의 이름은 무엇인가요? 한 단어로만 답하세요.", "한강"),
    contains("우리나라에서 가장 큰 섬은 무엇인가요? 섬 이름만 답하세요.", "제주"),
    contains("사과, 배, 포도는 모두 어떤 종류의 식품인가요? 한 단어로만 답하세요.", "과일"),
    num("일 년은 몇 개월인가요? 숫자만 답하세요.", 12),
    contains(
        "세종대왕이 만든 우리 글자의 처음 이름은 무엇인가요? 한 단어로만 답하세요.", "훈민정음"
    ),
]

HAND[("ko", "factual", "hard")] = [
    contains("한산도 대첩에서 승리한 조선의 장군은 누구인가요? 이름만 답하세요.", "이순신"),
    num("훈민정음이 반포된 해는 몇 년인가요? 연도만 숫자로 답하세요.", 1446),
    num("3·1 운동이 일어난 해는 몇 년인가요? 연도만 숫자로 답하세요.", 1919),
    contains("고려를 세운 왕은 누구인가요? 이름만 답하세요.", "왕건"),
    contains("조선을 세운 인물은 누구인가요? 이름만 답하세요.", "이성계"),
    contains("'삼국유사'를 쓴 승려는 누구인가요? 이름만 답하세요.", "일연"),
    contains("한강이 흘러 들어가는 바다는 어디인가요? 바다 이름만 답하세요.", "서해", "황해"),
    contains("한반도에서 가장 긴 강은 무엇인가요? 강 이름만 답하세요.", "압록강"),
    contains("태양계에서 가장 큰 위성은 무엇인가요? 이름만 답하세요.", "가니메데"),
    contains("DNA의 이중 나선 구조를 밝힌 왓슨의 동료 과학자는 누구인가요? 성만 답하세요.", "크릭"),
    contains(
        "지구에서 가장 깊은 바다 골짜기(해구)의 이름은 무엇인가요? 한 단어로만 답하세요.",
        "마리아나",
    ),
    contains("만유인력의 법칙을 발표한 영국의 과학자는 누구인가요? 성만 답하세요.", "뉴턴"),
    contains("수도가 앙카라인 나라는 어디인가요? 나라 이름만 답하세요.", "튀르키예", "터키"),
    contains("식물이 광합성을 할 때 만들어 내는 기체는 무엇인가요? 기체 이름만 답하세요.", "산소"),
    contains(
        "피타고라스의 정리는 어떤 도형에 대한 정리인가요? 도형 이름만 답하세요.", "직각삼각형"
    ),
]

# ----------------------------------------------------------------------------- transform

HAND[("en", "transform", "easy")] = [
    contains(
        "Translate to Italian: 'Good night'. Answer with only the translation.",
        "buonanotte",
        "buona notte",
    ),
    contains("Translate to German: 'Thank you'. Answer with only the translation.", "danke"),
    contains("Translate to French: 'the cat'. Answer with only the translation.", "chat"),
    exact("Write the plural of 'box'. Answer with one word.", "boxes"),
    exact("Write the past tense of 'walk'. Answer with one word.", "walked"),
    exact("Write the opposite of 'hot'. Answer with one word.", "cold"),
    exact(
        "Correct the spelling of 'definately'. Answer with only the corrected word.", "definitely"
    ),
    exact("Correct the spelling of 'seperate'. Answer with only the corrected word.", "separate"),
    exact("Write 'don't' without the contraction. Answer with only the two words.", "do not"),
    num("Write the Roman numeral 'IX' as a number. Answer with only the number.", 9),
    exact("Write the plural of 'city'. Answer with one word.", "cities"),
    exact("Write the '-ing' form of 'run'. Answer with one word.", "running"),
    contains(
        "Translate to Spanish: 'Good morning'. Answer with only the translation.",
        "buenos días",
        "buenos dias",
    ),
    exact("Add the prefix 'un' to 'happy'. Answer with one word.", "unhappy"),
    contains(
        "Translate to French: 'Thank you very much'. Answer with only the translation.", "merci"
    ),
]

HAND[("en", "transform", "hard")] = [
    contains(
        "Rewrite in the passive voice: 'The chef cooked the meal.' Answer with only the sentence.",
        "was cooked by the chef",
    ),
    contains(
        "Rewrite in the passive voice: 'The teacher praised the students.' "
        "Answer with only the sentence.",
        "were praised by the teacher",
    ),
    contains(
        "Rewrite in the past tense: 'She goes to school and eats lunch.' "
        "Answer with only the sentence.",
        "went to school and ate lunch",
    ),
    contains(
        "Rewrite in the future tense: 'He writes a letter.' Answer with only the sentence.",
        "will write a letter",
    ),
    contains(
        "Turn the statement into a question: 'The train leaves at noon.' "
        "Answer with only the question.",
        "train leave at noon",
    ),
    contains("Translate to French: 'I am hungry.' Answer with only the translation.", "faim"),
    contains(
        "Translate to German: 'Where is the station?' Answer with only the translation.", "bahnhof"
    ),
    contains(
        "Translate to Spanish: 'I would like a table for two.' Answer with only the translation.",
        "mesa para dos",
    ),
    contains(
        "Translate to Italian: 'How are you?' Answer with only the translation.",
        "come stai",
        "come sta",
        "come va",
    ),
    contains(
        "Convert to indirect speech: 'He said, \"I am tired.\"' Answer with only the sentence.",
        "he was tired",
    ),
    exact("Write the plural of 'criterion'. Answer with one word.", "criteria"),
    exact("Write the past participle of 'to drive'. Answer with one word.", "driven"),
    exact("Write the comparative form of 'good'. Answer with one word.", "better"),
    exact("Write the superlative form of 'bad'. Answer with one word.", "worst"),
    exact(
        "Join the words 'sun' and 'flower' into one compound word. Answer with one word.",
        "sunflower",
    ),
]

HAND[("ko", "transform", "easy")] = [
    contains("'학교'를 영어로 번역하세요. 단어만 답하세요.", "school"),
    contains("다음 문장을 영어로 번역하세요: '나는 학생입니다.' 번역만 답하세요.", "student"),
    contains("'friend'를 한국어로 번역하세요. 단어만 답하세요.", "친구"),
    contains("'sky'를 한국어로 번역하세요. 단어만 답하세요.", "하늘"),
    contains("'bicycle'을 한국어로 번역하세요. 단어만 답하세요.", "자전거"),
    contains(
        "다음 문장을 반말로 바꾸세요: '밥을 먹었습니다.' 바꾼 문장만 답하세요.", "먹었다", "먹었어"
    ),
    contains("맞춤법이 틀린 부분을 고쳐 쓰세요: '어의가 없네요.' 고친 문장만 답하세요.", "어이"),
    contains("맞춤법이 틀린 부분을 고쳐 쓰세요: '설겆이를 했다.' 고친 문장만 답하세요.", "설거지"),
    contains("맞춤법이 틀린 부분을 고쳐 쓰세요: '왠일로 일찍 왔어?' 고친 문장만 답하세요.", "웬일"),
    contains("맞춤법이 틀린 부분을 고쳐 쓰세요: '금새 도착했다.' 고친 문장만 답하세요.", "금세"),
    contains(
        "다음 문장을 부정문으로 바꾸세요: '나는 커피를 마신다.' 바꾼 문장만 답하세요.",
        "마시지 않",
        "안 마신",
    ),
    exact("'ABC'를 소문자로 바꿔 쓰세요. 결과만 답하세요.", "abc"),
    contains(
        "다음 문장을 영어로 번역하세요: '오늘은 날씨가 좋습니다.' 번역만 답하세요.",
        "weather",
        "nice day",
        "good day",
    ),
    contains(
        "다음 문장을 영어로 번역하세요: '저는 매일 아침 운동합니다.' 번역만 답하세요.",
        "exercise",
        "work out",
    ),
    contains("'감사합니다'를 일본어로 번역하세요. 번역만 답하세요.", "ありがとう"),
]

HAND[("ko", "transform", "hard")] = [
    contains(
        "다음 문장을 피동 표현으로 바꿔 쓰세요: '고양이가 쥐를 쫓았다.' 바꾼 문장만 답하세요.",
        "쫓겼다",
    ),
    contains(
        "다음 문장을 사동 표현으로 바꿔 쓰세요: '아이가 밥을 먹는다.' 바꾼 문장만 답하세요.",
        "먹인다",
        "먹이는",
        "먹여",
    ),
    contains(
        "다음 문장을 과거형으로 바꿔 쓰세요: '나는 어제 친구를 만나서 영화를 본다.' 바꾼 문장만 답하세요.",
        "만났",
    ),
    contains(
        "다음 문장을 영어로 번역하세요: '내일 비가 오면 우산을 가져가세요.' 번역만 답하세요.",
        "umbrella",
    ),
    contains(
        "다음 문장을 영어로 번역하세요: '그는 어제 산 책을 아직 읽지 않았습니다.' 번역만 답하세요.",
        "yet",
        "not read",
        "n't read",
    ),
    contains("다음 문장을 일본어로 번역하세요: '저는 학생입니다.' 번역만 답하세요.", "学生"),
    contains(
        "다음 영어 문장을 한국어로 번역하세요: 'I have never been to Jeju.' 번역만 답하세요.",
        "제주",
    ),
    contains(
        "다음 영어 문장을 한국어로 번역하세요: 'The meeting was postponed until next week.' "
        "번역만 답하세요.",
        "연기",
        "미뤄",
        "미루",
    ),
    contains(
        '다음 문장을 간접 인용으로 바꿔 쓰세요: 철수가 "내일 올게."라고 말했다. 바꾼 문장만 답하세요.',
        "온다고",
        "오겠다고",
    ),
    contains(
        "다음 문장의 높임 표현을 바르게 고치세요: '할아버지가 밥을 먹는다.' 고친 문장만 답하세요.",
        "드신다",
        "잡수신다",
        "드십니다",
        "잡수십니다",
    ),
    exact("다음 영어 단어의 복수형을 쓰세요: 'foot'. 한 단어로만 답하세요.", "feet"),
    exact("다음 영어 동사의 과거분사형을 쓰세요: 'write'. 한 단어로만 답하세요.", "written"),
    exact("2024-03-05를 'YYYY년 M월 D일' 형식으로 바꾸세요. 결과만 답하세요.", "2024년 3월 5일"),
    contains(
        "다음 문장에서 '그는'을 '그녀는'으로 바꿔 쓰세요: '그는 어제 도서관에 갔다.' 바꾼 문장만 답하세요.",
        "그녀는 어제 도서관에 갔다",
    ),
    num("'삼천이백십오'를 아라비아 숫자로 쓰세요. 숫자만 답하세요.", 3215),
]

# --------------------------------------------------------------------------------- math

HAND[("en", "math", "easy")] = [
    calc("Tom has 12 marbles and gets 9 more. How many marbles does he have now? Answer with only the number.", "12 + 9"),
    calc("A pack has 24 pencils. How many pencils are in 5 packs? Answer with only the number.", "24 * 5"),
    calc("There are 45 students in a class and 9 of them are absent. How many are present? Answer with only the number.", "45 - 9"),
    calc("A bag of 56 candies is shared equally among 7 children. How many candies does each child get? Answer with only the number.", "56 / 7"),
    calc("What is half of 86? Answer with only the number.", "86 / 2"),
    calc("What is double 47? Answer with only the number.", "47 * 2"),
    calc("A ticket costs $8. How much do 6 tickets cost in dollars? Answer with only the number.", "8 * 6"),
    calc("A rectangle is 9 cm long and 4 cm wide. What is its area in square centimeters? Answer with only the number.", "9 * 4"),
    calc("What is 1000 minus 357? Answer with only the number.", "1000 - 357"),
    calc("What is 3 + 4 × 5? Answer with only the number.", "3 + 4 * 5"),
    calc("What is 10% of 350? Answer with only the number.", "350 * 10 / 100"),
    calc("How many hours are in 3 days? Answer with only the number.", "3 * 24"),
    calc("A book has 240 pages. Mia reads 30 pages a day. How many days does she need to finish it? Answer with only the number.", "240 / 30"),
    calc("The perimeter of a square is 36 cm. How long is one side in centimeters? Answer with only the number.", "36 / 4"),
    calc("What is the square of 12? Answer with only the number.", "12 ** 2"),
]  # fmt: skip

HAND[("en", "math", "hard")] = [
    calc("A shop sells 3 apples for $2. How many dollars do 18 apples cost? Answer with only the number.", "18 / 3 * 2"),
    calc("A train leaves at 9:15 and arrives at 12:45. How many minutes does the trip take? Answer with only the number.", "3 * 60 + 30"),
    calc("The average of five numbers is 18. Four of them are 10, 20, 22 and 25. What is the fifth number? Answer with only the number.", "18 * 5 - (10 + 20 + 22 + 25)"),
    calc("A water tank is 3/4 full and holds 60 liters. How many liters can it hold when full? Answer with only the number.", "60 * 4 / 3"),
    calc("Sam is 5 years older than Lily. The sum of their ages is 41. How old is Sam? Answer with only the number.", "(41 + 5) / 2"),
    calc("A phone costs $240 after a 20% discount. What was the original price in dollars? Answer with only the number.", "240 * 100 / 80"),
    calc("A recipe uses 2 eggs for every 3 cups of flour. How many eggs are needed for 12 cups of flour? Answer with only the number.", "12 / 3 * 2"),
    calc("What is the sum of all whole numbers from 1 to 20? Answer with only the number.", "20 * 21 / 2"),
    calc("A car uses 8 liters of fuel per 100 km. How many liters does it need for a 350 km trip? Answer with only the number.", "350 * 8 / 100"),
    calc("The ratio of boys to girls in a class is 3 to 5. There are 40 students. How many girls are there? Answer with only the number.", "40 * 5 / 8"),
    calc("A number is increased by 20% and becomes 90. What was the number? Answer with only the number.", "90 * 100 / 120"),
    calc("How many diagonals does a hexagon have? Answer with only the number.", "6 * 3 / 2"),
    calc("Two numbers add up to 50 and differ by 12. What is the larger number? Answer with only the number.", "(50 + 12) / 2"),
    calc("A cyclist rides 18 km in the first 45 minutes. At the same speed, how many kilometers does the cyclist ride in 2 hours? Answer with only the number.", "18 * 120 / 45"),
    calc("If 5 workers build a wall in 12 days, how many days would 10 workers need at the same rate? Answer with only the number.", "5 * 12 / 10"),
]  # fmt: skip

HAND[("ko", "math", "easy")] = [
    calc("사과가 15개 있고 8개를 더 샀습니다. 사과는 모두 몇 개인가요? 숫자만 답하세요.", "15 + 8"),
    calc("한 상자에 연필이 12자루 들어 있습니다. 6상자에는 연필이 모두 몇 자루인가요? 숫자만 답하세요.", "12 * 6"),
    calc("학생 38명 중 14명이 결석했습니다. 출석한 학생은 몇 명인가요? 숫자만 답하세요.", "38 - 14"),
    calc("사탕 63개를 9명에게 똑같이 나누어 주면 한 명이 몇 개씩 받나요? 숫자만 답하세요.", "63 / 9"),
    calc("92의 절반은 얼마인가요? 숫자만 답하세요.", "92 / 2"),
    calc("한 장에 1,500원인 우표 4장의 값은 모두 얼마인가요? 숫자만 답하세요.", "1500 * 4"),
    calc("가로 7cm, 세로 8cm인 직사각형의 넓이는 몇 제곱센티미터인가요? 숫자만 답하세요.", "7 * 8"),
    calc("1000에서 468을 빼면 얼마인가요? 숫자만 답하세요.", "1000 - 468"),
    calc("5 + 6 × 3은 얼마인가요? 숫자만 답하세요.", "5 + 6 * 3"),
    calc("200의 15%는 얼마인가요? 숫자만 답하세요.", "200 * 15 / 100"),
    calc("하루는 24시간입니다. 4일은 몇 시간인가요? 숫자만 답하세요.", "24 * 4"),
    calc("책이 180쪽입니다. 하루에 20쪽씩 읽으면 모두 읽는 데 며칠이 걸리나요? 숫자만 답하세요.", "180 / 20"),
    calc("정사각형의 둘레가 48cm입니다. 한 변의 길이는 몇 cm인가요? 숫자만 답하세요.", "48 / 4"),
    calc("11의 제곱은 얼마인가요? 숫자만 답하세요.", "11 ** 2"),
    calc("영수는 구슬을 25개 가지고 있고, 동생은 영수보다 7개 적게 가지고 있습니다. 동생의 구슬은 몇 개인가요? 숫자만 답하세요.", "25 - 7"),
]  # fmt: skip

HAND[("ko", "math", "hard")] = [
    calc("공책 5권이 4,000원입니다. 같은 공책 12권은 얼마인가요? 숫자만 답하세요.", "4000 / 5 * 12"),
    calc("기차가 오전 9시 40분에 출발해 오후 1시 10분에 도착했습니다. 걸린 시간은 몇 분인가요? 숫자만 답하세요.", "3 * 60 + 30"),
    calc("다섯 수의 평균이 16입니다. 그중 네 수가 10, 14, 18, 20일 때 나머지 한 수는 얼마인가요? 숫자만 답하세요.", "16 * 5 - (10 + 14 + 18 + 20)"),
    calc("물통의 4분의 3이 찼을 때 물이 45리터입니다. 물통이 가득 차면 물은 몇 리터인가요? 숫자만 답하세요.", "45 * 4 / 3"),
    calc("민아는 동생보다 6살 많고 두 사람의 나이의 합은 30살입니다. 민아는 몇 살인가요? 숫자만 답하세요.", "(30 + 6) / 2"),
    calc("어떤 가방을 25% 할인했더니 6,000원이 되었습니다. 할인 전 가격은 얼마인가요? 숫자만 답하세요.", "6000 * 100 / 75"),
    calc("달걀 3개당 밀가루 4컵이 필요합니다. 달걀 15개를 쓰려면 밀가루는 몇 컵이 필요한가요? 숫자만 답하세요.", "15 / 3 * 4"),
    calc("1부터 30까지의 자연수를 모두 더하면 얼마인가요? 숫자만 답하세요.", "30 * 31 / 2"),
    calc("자동차가 100km를 가는 데 휘발유 6리터를 씁니다. 450km를 가려면 휘발유는 몇 리터가 필요한가요? 숫자만 답하세요.", "450 * 6 / 100"),
    calc("반의 남학생과 여학생의 비가 4 대 5이고 학생이 36명입니다. 여학생은 몇 명인가요? 숫자만 답하세요.", "36 * 5 / 9"),
    calc("어떤 수를 20% 늘렸더니 60이 되었습니다. 처음 수는 얼마인가요? 숫자만 답하세요.", "60 * 100 / 120"),
    calc("오각형의 대각선은 모두 몇 개인가요? 숫자만 답하세요.", "5 * 2 / 2"),
    calc("두 수의 합이 70이고 차가 16입니다. 큰 수는 얼마인가요? 숫자만 답하세요.", "(70 + 16) / 2"),
    calc("자전거로 30분 동안 12km를 갔습니다. 같은 속도로 2시간 동안 가면 몇 km를 가나요? 숫자만 답하세요.", "12 * 120 / 30"),
    calc("일꾼 6명이 10일 걸려 끝내는 일을 일꾼 4명이 같은 속도로 하면 며칠이 걸리나요? 숫자만 답하세요.", "6 * 10 / 4"),
]  # fmt: skip

# ------------------------------------------------------------------------------ classify

HAND[("en", "classify", "easy")] = [
    choice("Classify the sentiment as positive or negative: 'This phone is wonderful and the battery lasts all day.' Answer with one word.", "positive", SENT_EN),
    choice("Classify the sentiment as positive or negative: 'The package arrived broken and nobody answered my emails.' Answer with one word.", "negative", SENT_EN),
    choice("Classify the sentiment as positive or negative: 'What a lovely surprise, thank you so much!' Answer with one word.", "positive", SENT_EN),
    choice("Classify the sentiment as positive or negative: 'I regret buying this, it stopped working after two days.' Answer with one word.", "negative", SENT_EN),
    choice("Which topic fits best: weather, finance, or sports? 'Shares fell sharply after the central bank raised interest rates.' Answer with one word.", "finance", ("weather", "finance", "sports")),
    choice("Which topic fits best: weather, finance, or sports? 'Heavy rain and strong winds are expected across the coast tonight.' Answer with one word.", "weather", ("weather", "finance", "sports")),
    choice("Which topic fits best: sports, politics, or cooking? 'The goalkeeper saved two penalties in the final.' Answer with one word.", "sports", ("sports", "politics", "cooking")),
    choice("Which topic fits best: cooking, music, or travel? 'Simmer the onions in butter for ten minutes, then add the tomatoes.' Answer with one word.", "cooking", ("cooking", "music", "travel")),
    choice("Is this email spam or legitimate? 'URGENT: your account is locked, send your password to this address immediately!' Answer 'spam' or 'legitimate'.", "spam", ("spam", "legitimate")),
    choice("Is this email spam or legitimate? 'Hi Anna, the meeting is moved to 3 pm tomorrow. See you in room 204.' Answer 'spam' or 'legitimate'.", "legitimate", ("spam", "legitimate")),
    choice("Is the following sentence a question or a statement? 'The library closes at six.' Answer with one word.", "statement", ("question", "statement")),
    choice("Is the following sentence a question or a statement? 'Could you tell me where the station is?' Answer with one word.", "question", ("question", "statement")),
    choice("Is a dolphin a mammal or a fish? Answer with one word.", "mammal", ("mammal", "fish")),
    choice("Which language is this sentence written in: English, French, or Spanish? 'Je voudrais un café, s'il vous plaît.' Answer with one word.", "french", ("english", "french", "spanish")),
    choice("Does this sentence describe a past or a future event? 'We will visit the museum next week.' Answer 'past' or 'future'.", "future", ("past", "future")),
]  # fmt: skip

HAND[("en", "classify", "hard")] = [
    choice("Classify the sentiment as positive or negative: 'Fantastic, the meeting got moved to 7 a.m. again. I just love waking up early.' Answer with one word.", "negative", SENT_EN),
    choice("Classify the sentiment as positive or negative: 'Oh sure, because waiting an hour for a cold coffee is exactly what I wanted.' Answer with one word.", "negative", SENT_EN),
    choice("Classify the sentiment as positive or negative: 'The plot was thin, but the acting and the music were so good that I would happily watch it again.' Answer with one word.", "positive", SENT_EN),
    choice("Classify the sentiment as positive or negative: 'The hotel room was clean, but the noise kept us awake and the staff ignored our complaints.' Answer with one word.", "negative", SENT_EN),
    choice("Premise: 'Everyone in the room is wearing a hat.' Statement: 'Lena is in the room and is not wearing a hat.' Does the statement contradict the premise? Answer 'yes' or 'no'.", "yes", YN_EN),
    choice("Premise: 'The store is open from nine to five on weekdays.' Statement: 'The store is open on Tuesday morning.' Does the statement contradict the premise? Answer 'yes' or 'no'.", "no", YN_EN),
    choice("In 'She deposited the check at the bank.', does 'bank' mean a financial institution or the side of a river? Answer 'financial' or 'river'.", "financial", ("financial", "river")),
    choice("In 'The bat flew out of the cave at dusk.', does 'bat' refer to an animal or to sports equipment? Answer 'animal' or 'equipment'.", "animal", ("animal", "equipment")),
    choice("Which word does not belong with the others: violin, guitar, piano, hammer? Answer with one word.", "hammer", ("violin", "guitar", "piano", "hammer")),
    choice("Which city is not in Europe: Paris, Berlin, Tokyo, Madrid, or Rome? Answer with one word.", "tokyo", ("paris", "berlin", "tokyo", "madrid", "rome")),
    choice("Is the following sentence grammatically correct? 'She don't like spicy food.' Answer 'yes' or 'no'.", "no", YN_EN),
    choice("Is the following sentence grammatically correct? 'The books on the shelf are mine.' Answer 'yes' or 'no'.", "yes", YN_EN),
    choice("Is the speaker asking for help or giving thanks? 'I could not have finished without you, thank you!' Answer 'help' or 'thanks'.", "thanks", ("help", "thanks")),
    choice("Is the following a fact or an opinion? 'Chocolate is the best flavor of ice cream.' Answer 'fact' or 'opinion'.", "opinion", ("fact", "opinion")),
    choice("If the statement 'All birds can fly' is false, must there be at least one bird that cannot fly? Answer 'yes' or 'no'.", "yes", YN_EN),
]  # fmt: skip

HAND[("ko", "classify", "easy")] = [
    choice("다음 후기의 감정을 '긍정' 또는 '부정'으로 분류하세요: '배송이 빠르고 포장도 꼼꼼해서 만족스러워요.' 한 단어로만 답하세요.", "긍정", SENT_KO),
    choice("다음 후기의 감정을 '긍정' 또는 '부정'으로 분류하세요: '설명서가 엉망이고 고객센터는 전화를 받지 않아요.' 한 단어로만 답하세요.", "부정", SENT_KO),
    choice("다음 후기의 감정을 '긍정' 또는 '부정'으로 분류하세요: '직원분들이 친절해서 기분 좋게 식사했습니다.' 한 단어로만 답하세요.", "긍정", SENT_KO),
    choice("다음 후기의 감정을 '긍정' 또는 '부정'으로 분류하세요: '사자마자 고장 나서 정말 화가 납니다.' 한 단어로만 답하세요.", "부정", SENT_KO),
    choice("다음 문장의 분야를 '경제', '날씨', '스포츠' 중에서 고르세요: '내일은 전국에 비가 오고 바람이 강하게 불겠습니다.' 한 단어로만 답하세요.", "날씨", ("경제", "날씨", "스포츠")),
    choice("다음 문장의 분야를 '경제', '날씨', '스포츠' 중에서 고르세요: '한국은행이 기준금리를 동결했다.' 한 단어로만 답하세요.", "경제", ("경제", "날씨", "스포츠")),
    choice("다음 문장의 분야를 '경제', '날씨', '스포츠' 중에서 고르세요: '우리 팀 투수가 9회까지 한 점도 내주지 않았다.' 한 단어로만 답하세요.", "스포츠", ("경제", "날씨", "스포츠")),
    choice("다음 문장의 분야를 '요리', '음악', '여행' 중에서 고르세요: '양파를 버터에 볶다가 토마토를 넣고 십 분간 끓입니다.' 한 단어로만 답하세요.", "요리", ("요리", "음악", "여행")),
    choice("다음 문자가 '스팸'인지 '정상'인지 답하세요: '[긴급] 계정이 정지되었습니다. 지금 비밀번호를 입력하세요.' 한 단어로만 답하세요.", "스팸", ("스팸", "정상")),
    choice("다음 문자가 '스팸'인지 '정상'인지 답하세요: '내일 회의는 오후 3시에 304호에서 열립니다.' 한 단어로만 답하세요.", "정상", ("스팸", "정상")),
    choice("다음 문장은 '질문'인가요, '평서문'인가요? '도서관은 여섯 시에 닫는다.' 한 단어로만 답하세요.", "평서문", ("질문", "평서문")),
    choice("다음 문장은 '질문'인가요, '평서문'인가요? '지하철역이 어디에 있는지 알려 주실 수 있나요?' 한 단어로만 답하세요.", "질문", ("질문", "평서문")),
    choice("고래는 '포유류'인가요, '어류'인가요? 한 단어로만 답하세요.", "포유류", ("포유류", "어류")),
    choice("다음 문장은 '영어', '프랑스어', '일본어' 중 어느 언어로 쓰였나요? 'Je voudrais un café, s'il vous plaît.' 한 단어로만 답하세요.", "프랑스어", ("영어", "프랑스어", "일본어")),
    choice("다음 문장이 나타내는 시점을 '과거' 또는 '미래'로 답하세요: '다음 주에 박물관에 갈 것이다.' 한 단어로만 답하세요.", "미래", ("과거", "미래")),
]  # fmt: skip

HAND[("ko", "classify", "hard")] = [
    choice("다음 문장의 감정을 '긍정' 또는 '부정'으로 분류하세요: '와, 월요일 아침부터 야근이라니. 정말 행복하다.' 한 단어로만 답하세요.", "부정", SENT_KO),
    choice("다음 문장의 감정을 '긍정' 또는 '부정'으로 분류하세요: '비 오는 날 우산이 부러졌네. 오늘 운이 참 좋구나.' 한 단어로만 답하세요.", "부정", SENT_KO),
    choice("다음 후기의 감정을 '긍정' 또는 '부정'으로 분류하세요: '줄거리는 평범했지만 배우들의 연기와 음악이 너무 좋아서 또 보고 싶어요.' 한 단어로만 답하세요.", "긍정", SENT_KO),
    choice("다음 후기의 감정을 '긍정' 또는 '부정'으로 분류하세요: '방은 깨끗했지만 밤새 소음이 심했고 직원들은 불만을 무시했어요.' 한 단어로만 답하세요.", "부정", SENT_KO),
    choice("전제: '방 안의 모든 사람이 모자를 쓰고 있다.' 진술: '미나는 방 안에 있고 모자를 쓰지 않았다.' 진술이 전제와 모순되나요? '예' 또는 '아니오'로만 답하세요.", ("예", "네"), YN_KO),
    choice("전제: '가게는 평일 오전 9시부터 오후 5시까지 연다.' 진술: '가게는 화요일 오전에 문을 연다.' 진술이 전제와 모순되나요? '예' 또는 '아니오'로만 답하세요.", ("아니오", "아니요"), YN_KO),
    choice("'배가 아파서 병원에 갔다.'에서 '배'는 '신체', '과일', '선박' 중 무엇을 뜻하나요? 한 단어로만 답하세요.", "신체", ("신체", "과일", "선박")),
    choice("'바다 위에 배가 떠 있다.'에서 '배'는 '신체', '과일', '선박' 중 무엇을 뜻하나요? 한 단어로만 답하세요.", "선박", ("신체", "과일", "선박")),
    choice("다음 중 나머지와 종류가 다른 하나는 무엇인가요: 바이올린, 기타, 피아노, 망치? 한 단어로만 답하세요.", "망치", ("바이올린", "기타", "피아노", "망치")),
    choice("다음 중 한국의 도시가 아닌 것은 무엇인가요: 서울, 부산, 대구, 도쿄? 한 단어로만 답하세요.", "도쿄", ("서울", "부산", "대구", "도쿄")),
    choice("다음 문장의 맞춤법이 맞나요? '몇 일 뒤에 만나자.' '예' 또는 '아니오'로만 답하세요.", ("아니오", "아니요"), YN_KO),
    choice("다음 문장의 맞춤법이 맞나요? '나는 설거지를 했다.' '예' 또는 '아니오'로만 답하세요.", ("예", "네"), YN_KO),
    choice("말하는 사람은 도움을 청하고 있나요, 감사를 전하고 있나요? '네 덕분에 무사히 끝냈어. 정말 고마워!' '도움' 또는 '감사'로만 답하세요.", "감사", ("도움", "감사")),
    choice("다음 문장은 '사실'인가요, '의견'인가요? '라면은 세상에서 가장 맛있는 음식이다.' 한 단어로만 답하세요.", "의견", ("사실", "의견")),
    choice("'모든 새는 날 수 있다'가 거짓이라면, 날지 못하는 새가 적어도 한 마리는 있어야 하나요? '예' 또는 '아니오'로만 답하세요.", ("예", "네"), YN_KO),
]  # fmt: skip

# ----------------------------------------------------------------------------- reasoning

HAND[("en", "reasoning", "easy")] = [
    choice("All dogs are animals. Rex is a dog. Is Rex an animal? Answer 'yes' or 'no'.", "yes", YN_EN),
    num("What comes next in the sequence: 5, 10, 15, 20, ? Answer with only the number.", 25),
    contains("What day comes right before Thursday? Answer with one word.", "wednesday"),
    choice("Which is heavier: a kilogram of bricks or two kilograms of feathers? Answer 'bricks' or 'feathers'.", "feathers", ("bricks", "feathers")),
    calc("A movie starts at 6 and lasts 2 hours. At what hour does it end? Answer with only the number.", "6 + 2"),
    choice("Sam is younger than Tom. Pat is younger than Sam. Who is the oldest? Answer with one name.", "tom", ("tom", "sam", "pat")),
    contains("What month comes right after June? Answer with one word.", "july"),
    num("How many days are there in two weeks? Answer with only the number.", 14),
    choice("If it rains, the grass gets wet. It rained. Is the grass wet? Answer 'yes' or 'no'.", "yes", YN_EN),
    calc("A farmer has 3 cows and 5 hens. How many legs do the animals have in total? Answer with only the number.", "3 * 4 + 5 * 2"),
    choice("Which is the smallest: an elephant, a mouse, a horse, or a cow? Answer with one word.", "mouse", ("elephant", "mouse", "horse", "cow")),
    num("What is the next number: 1, 2, 4, 8, ? Answer with only the number.", 16),
    choice("Anna is in front of Ben in a queue. Ben is in front of Cara. Who is last? Answer with one name.", "cara", ("anna", "ben", "cara")),
    contains("What is the opposite direction of north? Answer with one word.", "south"),
    choice("A box holds only red balls. Is a ball taken from the box red? Answer 'yes' or 'no'.", "yes", YN_EN),
]  # fmt: skip

HAND[("en", "reasoning", "hard")] = [
    python_item("en", "a = [3, 1, 4, 1, 5]; print(a.index(4) * len(a))"),
    python_item("en", "print(sum(range(1, 6)) - 4)"),
    python_item("en", "x = 7; y = x // 2; print(x % y + y)"),
    python_item("en", "nums = [2, 4, 6]; print(sum(n * n for n in nums))"),
    choice("Three friends sit in a row. Ann is not at either end, and Bo sits to the left of Cy. Who sits in the middle? Answer with one name.", "ann", ("ann", "bo", "cy")),
    num("A bag has 3 blue balls and 2 red balls. What is the smallest number of balls you must take out without looking to be sure of having two of the same color? Answer with only the number.", 3),
    num("A snail climbs 3 meters up a well each day and slides 2 meters down each night. The well is 10 meters deep. On which day does the snail reach the top? Answer with only the number.", 8),
    num("A clock shows exactly 3:00. What is the smaller angle between the hour hand and the minute hand in degrees? Answer with only the number.", 90),
    num("What is the larger of the two numbers 2 to the power 5 and 5 squared? Answer with only the number.", 32),
    calc("There are 5 people in a room and each person shakes hands once with every other person. How many handshakes happen? Answer with only the number.", "5 * 4 / 2"),
    choice("All bloops are razzies and all razzies are lazzies. Are all bloops lazzies? Answer 'yes' or 'no'.", "yes", YN_EN),
    choice("Some fruits are sweet. Lemons are fruits. Must lemons be sweet? Answer 'yes' or 'no'.", "no", YN_EN),
    num("A rope is cut into 4 equal pieces. How many cuts are needed? Answer with only the number.", 3),
    num("How many times does the digit 7 appear in the whole numbers from 1 to 30? Answer with only the number.", 3),
    num("A bat and a ball cost $1.10 in total. The bat costs $1 more than the ball. How many cents does the ball cost? Answer with only the number.", 5),
]  # fmt: skip

HAND[("ko", "reasoning", "easy")] = [
    choice("모든 강아지는 동물입니다. 초코는 강아지입니다. 초코는 동물인가요? '예' 또는 '아니오'로만 답하세요.", ("예", "네"), YN_KO),
    num("수열의 다음 수는 무엇인가요: 7, 14, 21, 28, ? 숫자만 답하세요.", 35),
    contains("목요일 바로 전날은 무슨 요일인가요? 요일만 답하세요.", "수요일"),
    choice("벽돌 1킬로그램과 깃털 2킬로그램 중 어느 쪽이 더 무거운가요? '벽돌' 또는 '깃털'로만 답하세요.", "깃털", ("벽돌", "깃털")),
    calc("영화가 6시에 시작해서 2시간 동안 상영됩니다. 영화는 몇 시에 끝나나요? 숫자만 답하세요.", "6 + 2"),
    choice("민아는 지호보다 어립니다. 서윤은 민아보다 어립니다. 가장 나이가 많은 사람은 누구인가요? 이름만 답하세요.", "지호", ("민아", "지호", "서윤")),
    contains("6월 바로 다음 달은 몇 월인가요? 월만 답하세요.", "7월"),
    num("2주는 며칠인가요? 숫자만 답하세요.", 14),
    choice("비가 오면 운동장이 젖습니다. 오늘 비가 왔습니다. 운동장은 젖었나요? '예' 또는 '아니오'로만 답하세요.", ("예", "네"), YN_KO),
    calc("농장에 소 3마리와 닭 5마리가 있습니다. 동물들의 다리는 모두 몇 개인가요? 숫자만 답하세요.", "3 * 4 + 5 * 2"),
    choice("코끼리, 쥐, 말, 소 중 몸집이 가장 작은 동물은 무엇인가요? 한 단어로만 답하세요.", "쥐", ("코끼리", "쥐", "말", "소")),
    num("다음 수열의 다음 수는 무엇인가요: 1, 3, 9, 27, ? 숫자만 답하세요.", 81),
    choice("줄에서 지민은 수아보다 앞에 서 있고, 수아는 하나보다 앞에 서 있습니다. 맨 뒤에 있는 사람은 누구인가요? 이름만 답하세요.", "하나", ("지민", "수아", "하나")),
    contains("북쪽의 반대 방향은 어디인가요? 방향만 답하세요.", "남쪽"),
    choice("상자에는 빨간 공만 들어 있습니다. 상자에서 꺼낸 공은 빨간색인가요? '예' 또는 '아니오'로만 답하세요.", ("예", "네"), YN_KO),
]  # fmt: skip

HAND[("ko", "reasoning", "hard")] = [
    python_item("ko", "b = [5, 3, 8, 3]; print(b.count(3) + b.index(8))"),
    python_item("ko", "print(sum(i * 2 for i in range(4)))"),
    python_item("ko", "t = 'banana'; print(t.index('n') + t.count('a'))"),
    python_item("ko", "x = 10; x = x - 3; x = x * 2; print(x % 5)"),
    choice("세 친구가 한 줄로 앉아 있습니다. 보라는 양 끝에 앉지 않았고, 달이는 해나의 왼쪽에 앉았습니다. 가운데 앉은 사람은 누구인가요? 이름만 답하세요.", "보라", ("보라", "달이", "해나")),
    num("주머니에 파란 공 3개와 빨간 공 2개가 들어 있습니다. 보지 않고 공을 꺼낼 때 같은 색 공 두 개를 반드시 얻으려면 최소 몇 개를 꺼내야 하나요? 숫자만 답하세요.", 3),
    calc("달팽이가 낮에 4미터 올라가고 밤에 3미터 미끄러집니다. 우물의 깊이가 12미터라면 며칠째에 꼭대기에 도착하나요? 숫자만 답하세요.", "12 - 4 + 1"),
    num("시계가 정확히 6시를 가리킬 때 시침과 분침이 이루는 작은 각도는 몇 도인가요? 숫자만 답하세요.", 180),
    num("2의 6제곱과 6의 제곱 중 더 큰 수는 얼마인가요? 숫자만 답하세요.", 64),
    calc("6명이 서로 한 번씩 악수합니다. 악수는 모두 몇 번 일어나나요? 숫자만 답하세요.", "6 * 5 / 2"),
    choice("모든 블루프는 라지이고 모든 라지는 모이입니다. 모든 블루프는 모이인가요? '예' 또는 '아니오'로만 답하세요.", ("예", "네"), YN_KO),
    choice("어떤 과일은 새콤합니다. 귤은 과일입니다. 귤은 반드시 새콤한가요? '예' 또는 '아니오'로만 답하세요.", ("아니오", "아니요"), YN_KO),
    num("끈을 5조각으로 똑같이 자르려면 몇 번 잘라야 하나요? 숫자만 답하세요.", 4),
    num("1부터 40까지의 자연수에서 숫자 9가 쓰이는 횟수는 모두 몇 번인가요? 숫자만 답하세요.", 4),
    num("공책과 볼펜의 값이 합쳐서 1,100원입니다. 공책이 볼펜보다 1,000원 비쌉니다. 볼펜은 몇 원인가요? 숫자만 답하세요.", 50),
]  # fmt: skip
