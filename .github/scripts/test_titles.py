import unittest

import scrape_jobs

EE = [
    'Electrical Engineering Intern',
    'Hardware Design Intern - Summer 2027',
    'FPGA Engineer Co-op',
    'Analog IC Design Intern',
    'RF Engineering Intern',
    'Power Systems Engineering Intern',
    'Embedded Hardware Intern',
    'Avionics Systems Engineering Intern',
    'PCB Design Intern',
    'Signal Integrity Intern',
]
NOT_EE = [
    'Software Engineering Intern',
    'Avionics Software Intern',
    'Systems Engineer Intern',
    'Mechanical Engineering Intern',
    'Marketing Intern',
]
INTERNSHIPS = [
    'Electrical Intern',
    'Hardware Internship',
    'Summer Interns - Hardware',
    'Engineering Intern2027',
    'FPGA Engineer Co-op',
    'Student Technician',
]
NOT_INTERNSHIPS = [
    'Electrical Engineer',
    'New Grad Electrical Engineer',
    'Internal Auditor',
    'Hardware Specialist, International',
]


class TitleTests(unittest.TestCase):
    def check(self, rule, titles, expected):
        for title in titles:
            with self.subTest(title=title):
                self.assertEqual(rule(title), expected)

    def test_ee(self):
        self.check(scrape_jobs.is_ee_title, EE, True)
        self.check(scrape_jobs.is_ee_title, NOT_EE, False)

    def test_internship(self):
        self.check(scrape_jobs.is_internship, INTERNSHIPS, True)
        self.check(scrape_jobs.is_internship, NOT_INTERNSHIPS, False)


if __name__ == '__main__':
    unittest.main()
