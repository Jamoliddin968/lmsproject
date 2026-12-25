from django.db.models import TextChoices


class MonthChoices(TextChoices):
    JAN = "1", "Yanvar"
    FEB = "2", "Fevral"
    MAR = "3", "Mart"
    APR = "4", "Aprel"
    MAY = "5", "May"
    JUN = "6", "Iyun"
    JUL = "7", "Iyul"
    AUG = "8", "Avgust"
    SEP = "9", "Sentyabr"
    OCT = "10", "Oktyabr"
    NOV = "11", "Noyabr"
    DEC = "12", "Dekabr"
