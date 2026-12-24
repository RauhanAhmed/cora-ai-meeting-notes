"""English that a speech model spelled out in Hindi letters is noticed; Hindi and mixed speech is left alone."""
import pytest

from speech_worker import english_in_hindi_letters


@pytest.mark.parametrize("text, expected", [
    ("गुड मॉर्निंग एवरीवन लेट अस रिव्यू द गार्डन प्लान फॉर द स्प्रिंग फेस्टिवल एंड एग्री ऑन द बजट.", True),
    ("आज की मीटिंग में हम प्रोजेक्ट का स्टेटस और बजट डिस्कस करेंगे।", False),
    ("सर्वर पर डिप्लॉयमेंट हो गया है, लेकिन लॉगिन पेज में अभी एरर आ रहा है।", False),
    ("वी कैन डू इट लेकिन क्लाइंट को पहले रिपोर्ट भेजनी है।", False),
    ("मुझे लगता है कि टू डू लिस्ट ऑन फॉर डेडलाइन", False),
    ("Let us review the plan.", False), ("", False),
])
def test_english_in_hindi_letters(text, expected):
    assert english_in_hindi_letters(text) is expected
