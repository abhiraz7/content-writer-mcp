---
title: Overview of WCAG (Web Content Accessibility Guidelines)
specialisation: Common (all B.Ed specialisations)
applies_to:
  - Hearing Impairment (HI)
  - Intellectual Disability (ID)
  - Multiple Disabilities (MD)
  - Specific Learning Disability (SLD)
  - Autism Spectrum Disorder (ASD)
  - Visual Impairment (VI)
paper_code: B6(e)
unit_number: 5
syllabus_reference_file: Bechlor of Education Course overview/BEd_HI_Course_Units.md
status: notes available
syllabus_topics:
  - "5.5 Overview of WCAG (Web Content Access Guidelines)"
seo_title: "WCAG Accessibility Guidelines - B.Ed Notes"
seo_description: "WCAG के POUR principles, accessible digital content, conformance levels और inclusive e-learning examples समझें।"
focus_keyword: "WCAG accessibility guidelines"
---

# Overview of WCAG (Web Content Accessibility Guidelines)

## Meaning and Purpose

**Web Content Accessibility Guidelines (WCAG)** web content को अधिक accessible बनाने के लिए World Wide Web Consortium (W3C) के Web Accessibility Initiative (WAI) द्वारा विकसित guidelines का समूह है। इसका उद्देश्य यह सुनिश्चित करने में मदद करना है कि people with disabilities websites और digital content को perceive, navigate, understand और use कर सकें। WCAG text pages, forms, images, video, interactive controls और अन्य web content पर लागू होने वाले testable success criteria देता है। Official overview: https://www.w3.org/WAI/standards-guidelines/wcag/.

Education में WCAG की relevance व्यापक है। Digital textbook, online quiz, learning management system, school portal, virtual classroom resources और admission form सभी web content के उदाहरण हो सकते हैं। यदि learner keyboard से button activate नहीं कर पाता, screen reader image का अर्थ नहीं पढ़ सकता, captions के बिना lecture समझ नहीं पाता या poor contrast के कारण text नहीं पढ़ सकता, तो technology उपलब्ध होने के बावजूद access अधूरा रहता है।

WCAG को केवल disability-specific tool की तरह नहीं देखना चाहिए। Clear structure, captions, keyboard navigation और predictable interface many users की usability सुधारते हैं: जैसे temporary injury वाले student, noisy environment में पढ़ने वाला learner या mobile device से access करने वाला व्यक्ति। फिर भी universal benefit का अर्थ specific accommodations की आवश्यकता समाप्त होना नहीं है।

## The Four Principles: POUR

WCAG 2 guidelines चार core principles के अंतर्गत व्यवस्थित हैं: **Perceivable, Operable, Understandable and Robust (POUR)**. ये principles याद रखने के लिए useful framework देते हैं, लेकिन actual conformance detailed success criteria और testing से निर्धारित होती है।

## 1. Perceivable

Information और user interface components ऐसे ढंग से प्रस्तुत हों कि users उन्हें अपनी sensory access के अनुसार perceive कर सकें। यदि content केवल एक sensory mode में उपलब्ध है, तो कुछ learners उसे access नहीं कर पाएँगे।

### Text Alternatives

Meaningful images, diagrams, icons और non-text controls के लिए appropriate text alternative जरूरी है। Screen reader user को यह समझना चाहिए कि image में क्या है और वह page के उद्देश्य से कैसे जुड़ी है। Decorative image के लिए empty alt attribute उपयुक्त हो सकता है ताकि screen reader अनावश्यक विवरण न पढ़े। Alt text का उद्देश्य image को शब्दशः सजाना नहीं, बल्कि आवश्यक information देना है।

उदाहरण के लिए, science lesson में plant structure का labelled diagram हो तो alternative text या adjacent explanation मुख्य parts और relationships बतानी चाहिए। केवल “image of plant” कहना educational information को नहीं पहुँचाता। Complex chart के लिए concise alt text के साथ detailed data table या textual summary आवश्यक हो सकती है।

### Captions and Alternatives for Audio/Video

Pre-recorded video में meaningful speech और relevant audio information के लिए captions hearing-impaired users को content तक पहुँच देते हैं। Captions केवल automatic transcription पर निर्भर हों तो subject vocabulary और speaker names में errors हो सकते हैं; इसलिए educational materials को review करना चाहिए। Audio-only content के लिए transcript दिया जा सकता है। Video की essential visual information, यदि narration में नहीं आती, तो audio description या textual description से उपलब्ध कराई जा सकती है।

Captions, subtitles और sign-language interpretation एक जैसे नहीं हैं। Captions spoken dialogue के साथ meaningful sound information भी represent कर सकते हैं; subtitles सामान्यतः spoken words के text rendering पर केंद्रित होते हैं; sign-language interpretation signed language में content को प्रस्तुत करती है। Learner group और content purpose के अनुसार अलग supports की आवश्यकता हो सकती है।

### Colour, Contrast and Presentation

Information केवल colour से convey नहीं करनी चाहिए। यदि chart में red और green lines हैं, तो labels, patterns या line styles भी हों ताकि colour perception अलग होने पर distinction बना रहे। Text और background में पर्याप्त contrast हो; text zoom करने पर content cut off न हो; layout अलग screen sizes पर reflow कर सके। Text को image के भीतर डालने से search, resizing और screen-reader access कठिन हो सकता है।

## 2. Operable

Interface और navigation controls का उपयोग विभिन्न access methods से संभव होना चाहिए। कोई भी required interaction केवल mouse, complex gesture या time-critical movement पर निर्भर नहीं होना चाहिए जब equivalent accessible method आवश्यक हो।

### Keyboard Accessibility

Keyboard users Tab, Shift+Tab, Enter, Space और arrow keys जैसे supported interactions से focus और controls तक पहुँचते हैं। सभी meaningful controls keyboard से operate हो सकें; focus order logical हो और visible focus indicator से पता चले कि वर्तमान चयन कहाँ है। “Keyboard trap” में focus किसी component में फँस जाए और user उससे बाहर न निकल सके: ऐसी design barrier बनती है।

Online quiz का example लें: learner screen reader और keyboard से question पढ़ सकता है, radio options select कर सकता है, next question पर जा सकता है और submit कर सकता है। यदि submit button केवल mouse hover पर दिखाई देता है या focus order instruction से सीधे result पर चला जाता है, तो test access बाधित होता है।

### Time, Motion and Navigation

Timed tasks में जहाँ appropriate हो, learner को time limit बढ़ाने या pause करने का विकल्प देना आवश्यक हो सकता है। Not every timer must be removed; examination integrity और task purpose relevant रहते हैं, लेकिन time adjustment की जरूरत को accessible design में सोचना चाहिए। Unnecessary flashing या motion कुछ learners के लिए distraction या safety concern बना सकता है; animation controls और reduced-motion support उपयोगी हो सकते हैं।

Consistent navigation, meaningful link labels और clear page structure users को यह समझने में मदद करते हैं कि वे कहाँ हैं और अगला action क्या होगा। “Click here” कई बार link का purpose नहीं बताता; “Download Unit 2 accessible notes” अधिक descriptive है।

## 3. Understandable

Information और interface का content तथा behaviour समझने योग्य और predictable होना चाहिए। WCAG के इस principle का अर्थ यह नहीं कि हर subject आसान बना दिया जाए; कठिन academic concept को accessible organisation, clear instructions और meaningful feedback के साथ प्रस्तुत किया जा सकता है।

### Readable Text and Language

Page की language programmatically identifiable होनी चाहिए जहाँ applicable हो, ताकि assistive technologies सही pronunciation rules चुन सकें। Unexplained abbreviations, long blocks of dense text और inconsistent terminology comprehension में barrier बन सकते हैं। Learner की age, language background और subject level के अनुसार explanation और glossary देना मददगार है।

Special education context में instructions specific रखें। “Activity complete करें” की जगह task के required steps, response format और submission point स्पष्ट करें। Visual schedule या example response कुछ learners के लिए उपयोगी हो सकता है। ये pedagogical supports हैं; केवल सरल भाषा लिखने से WCAG के सभी criteria अपने-आप पूरे नहीं हो जाते।

### Predictable Interaction and Error Support

Navigation और repeated controls consistent हों। यदि एक page पर “Next” button आगे ले जाता है, तो दूसरी जगह बिना सूचना के वही control unrelated action न करे। Forms में labels, required fields और error messages स्पष्ट हों। User ने email address गलत डाला है तो error message बताए कि correction कहाँ चाहिए; केवल “Invalid” लिखना पर्याप्त सहायता नहीं देता।

Assessment platform में selected answer, saved status और submit result की clear feedback learner को action का परिणाम समझने देती है। Error correction का option रखने से accidental submission और uncertainty घट सकती है।

## 4. Robust

Content और interface इस तरह बनाए जाएँ कि browsers और assistive technologies सहित विभिन्न user agents के साथ विश्वसनीय रूप से काम कर सकें। Semantic HTML, correct labels, heading hierarchy और standard controls robust access में योगदान देते हैं। Custom widget यदि सामान्य controls की तरह coded नहीं है, तो screen reader या keyboard उसे गलत पहचान सकता है।

Education platforms में robust design का practical test यह है कि meaningful content केवल visual presentation पर निर्भर न हो, form fields accessible names रखें, status messages assistive technologies तक पहुँचें और common browser/assistive technology combinations में essential tasks पूरे किए जा सकें। Standards-following markup उपयोगी आधार देता है, फिर भी real user testing आवश्यक है।

## WCAG Versions and Conformance

WCAG 2.0, 2.1 और 2.2 जैसे versions प्रकाशित हुए हैं। WCAG 2.2 में earlier versions के criteria पर अतिरिक्त criteria जोड़े गए हैं। W3C अपने official guidance में latest WCAG 2 version उपयोग करने की सलाह देता है; specific procurement या legal requirement में applicable version/standard को अलग से देखना चाहिए। WCAG 2.2 overview: https://www.w3.org/WAI/standards-guidelines/wcag/.

WCAG success criteria के conformance levels **A, AA and AAA** हैं। ये accessibility requirements को अलग levels में व्यवस्थित करते हैं। किसी website को “accessible” कह देना formal conformance का प्रमाण नहीं है; applicable success criteria के अनुसार evaluation जरूरी है। सामान्य project practice में requirement और risk के अनुरूप target level तय किया जाता है। AAA प्रत्येक page के लिए हमेशा achievable या appropriate target नहीं होता; conformance claim को clearly state करना चाहिए कि कौन-सा version और level evaluate किया गया।

WCAG guidance standards है, पर हर country या education system में उसके legal adoption और enforcement का status समान नहीं होता। Institutional policy, public-sector requirements, procurement contracts और applicable law को देखकर compliance obligations तय किए जाते हैं। WCAG के technical criteria और किसी specific jurisdiction का law एक ही चीज़ नहीं हैं।

## Accessible Educational Content: A Practical Example

मान लीजिए teacher online mathematics assessment तैयार करता है। उसे WCAG principles को task design में शामिल करना चाहिए:

- Perceivable: Graph के साथ text summary या data table उपलब्ध हो; question instructions screen reader से पढ़े जा सकें।
- Operable: सभी answer options keyboard से select हों; visible focus indicator मौजूद हो।
- Understandable: Instructions concise हों, units और required response format स्पष्ट हों, errors actionable हों।
- Robust: Form controls के labels सही हों और common browsers तथा assistive technologies में responses काम करें।

इसी तरह recorded lecture में captions, searchable transcript और described visual demonstration learner access सुधारते हैं। PPT या PDF को accessible बनाने के लिए genuine text, meaningful headings, reading order, table headers, sufficient contrast और useful link descriptions जरूरी हैं। Image-only scanned document को केवल upload कर देना accessible digital material नहीं बनाता।

## Accessibility Evaluation Methods

WCAG evaluation में automated tools कुछ common issues पहचान सकते हैं, जैसे missing accessible name या insufficient colour contrast। लेकिन automated scan हर issue नहीं पकड़ सकता। Alt text meaningful है या नहीं, captions accurate हैं या नहीं, focus order logical है या नहीं और language understandable है या नहीं: इनकी manual review की जरूरत पड़ती है।

Keyboard-only testing, screen-reader testing, zoom/reflow review, caption review और users with disabilities से feedback मिलना valuable है। Evaluation को representative tasks पर केंद्रित करें: क्या learner sign in कर सकता है, lesson तक पहुँच सकता है, content पढ़/सुन सकता है, question answer कर सकता है और result या feedback समझ सकता है? इसी तरह के task-based checks वास्तविक usability सामने लाते हैं।

## Role of the Teacher and Institution

Teacher को content upload करने के समय headings, reading order, text alternatives, captions और document permissions पर ध्यान देना चाहिए। अगर source resource inaccessible है, तो alternative format या accessible equivalent की व्यवस्था करें और issue relevant platform team को report करें। केवल learner को अलग से “किसी से पढ़वा लेने” को कहना inclusive access का पर्याप्त विकल्प नहीं है।

Institution को procurement और quality assurance में accessibility requirements शामिल करनी चाहिए। Content creators को guidance और training मिले; digital library में accessible formats उपलब्ध हों; learners के feedback को review किया जाए; और accessibility issues के समाधान के लिए responsible staff तथा timeline हो। Accessibility एक one-time checkbox नहीं, ongoing design, testing और maintenance practice है।

## Exam Point

WCAG web content accessibility के लिए internationally recognised technical guidelines देता है। POUR principles, Perceivable, Operable, Understandable, Robust, content perception, interaction, comprehension और compatibility को व्यवस्थित करते हैं। वास्तविक conformance version-specific success criteria से जाँची जाती है और accessible education के लिए automated checks के साथ manual testing तथा disabled users की feedback भी जरूरी है।

## Quick Revision

| Principle | Educational example |
|---|---|
| Perceivable | Images के text alternatives, video captions |
| Operable | Keyboard navigation, visible focus, usable controls |
| Understandable | Clear instructions, consistent navigation, helpful errors |
| Robust | Semantic controls और assistive technology compatibility |
| Conformance | Applicable WCAG version और success criteria के विरुद्ध evaluation |
