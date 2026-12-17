from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import sparse
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.preprocessing import OneHotEncoder

ROOT = Path(__file__).resolve().parents[2]
DATA_PATH = ROOT / "data" / "raw" / "dataset-sots-seti-banki-5cols.xlsx"
FIGURES_DIR = ROOT / "reports" / "figures"
TABLES_DIR = ROOT / "reports" / "tables"


class ReviewMarkModel:
    # Категориальный фактор: направление бизнеса
    FEATURES = ["company"]
    # Порог частоты и потолок словаря для текстовых признаков
    TEXT_MIN_DF = 5
    TEXT_MAX_FEATURES = 2000

    # Читает выгрузку и оставляет отзывы с числовой оценкой
    def load(self):
        columns = ["review_dttm", "company", "review_mark", "review_text"]
        frame = pd.read_excel(DATA_PATH, usecols=columns)
        frame = frame.replace({"None": np.nan, "": np.nan})
        mark = pd.to_numeric(frame["review_mark"], errors="coerce")
        self.frame = frame[mark.notna()].copy()
        self.frame["review_dttm"] = pd.to_datetime(self.frame["review_dttm"])
        self.frame["review_text"] = self.frame["review_text"].fillna("")
        self.frame["company"] = self.frame["company"].fillna("нет").astype(str)
        self.target = mark[mark.notna()].astype(float)
        return self

    # Готовит текстовую колонку: убирает лишние пробелы
    def prepare(self):
        self.frame["review_text"] = (
            self.frame["review_text"].astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
        )
        return self

    # Делит отзывы по дате: 80 процентов ранних идут в обучение, остальные в тест
    def split(self):
        train = self._train_mask()
        self.train_index = self.frame.index[train]
        self.test_index = self.frame.index[~train]
        return self

    # Отмечает 80 процентов самых ранних отзывов как обучающие
    def _train_mask(self):
        ordered = self.frame["review_dttm"].sort_values().index
        count = int(len(ordered) * 0.8)
        return self.frame.index.isin(ordered[:count])

    # Строит словарь по обучающей части и обучает линейную регрессию
    def fit(self):
        train = self.frame.loc[self.train_index]
        self.vectorizer = TfidfVectorizer(
            lowercase=True,
            ngram_range=(1, 1),
            min_df=self.TEXT_MIN_DF,
            max_features=self.TEXT_MAX_FEATURES,
        )
        self.vectorizer.fit(train["review_text"])
        self.encoder = OneHotEncoder(
            drop="first",
            handle_unknown="ignore",
            sparse_output=True,
        )
        self.encoder.fit(train[self.FEATURES])
        self.features = np.concatenate([
            np.array([f"word_{word}" for word in self.vectorizer.get_feature_names_out()]),
            self.encoder.get_feature_names_out(self.FEATURES),
        ])
        matrix = self._design(train)
        self.model = LinearRegression().fit(matrix, train["review_mark"].astype(float))
        # Вторая оценка нужна только ради p-value и доверительных интервалов
        dense = sparse.csr_matrix(matrix).toarray()
        exog = pd.DataFrame(sm.add_constant(dense), columns=["const", *self.features])
        self.ols = sm.OLS(train["review_mark"].astype(float).to_numpy(), exog).fit()
        return self

    # Считает R2, скорректированный R2, MAE и RMSE на обучении и тесте
    def metrics(self):
        rows = {}
        for name, index in (("train", self.train_index), ("test", self.test_index)):
            predicted = self._predict(index)
            actual = self.target.loc[index]
            r2 = r2_score(actual, predicted)
            n = len(actual)
            k = len(self.features)
            rows[name] = {
                "R2": r2,
                "R2_adj": 1 - (1 - r2) * (n - 1) / (n - k - 1),
                "MAE": mean_absolute_error(actual, predicted),
                "RMSE": np.sqrt(mean_squared_error(actual, predicted)),
            }
        self.metrics_frame = pd.DataFrame(rows).T
        TABLES_DIR.mkdir(parents=True, exist_ok=True)
        self.metrics_frame.to_csv(TABLES_DIR / "metrics.csv", float_format="%.3f")
        return self.metrics_frame

    # Собирает коэффициенты с p-value и доверительными интервалами
    def coefficients(self):
        params = self.ols.params.drop("const")
        pvalues = self.ols.pvalues.drop("const")
        interval = self.ols.conf_int().drop("const")
        table = pd.DataFrame(
            {
                "feature": params.index,
                "coef": params.to_numpy(),
                "pvalue": pvalues.to_numpy(),
                "ci_low": interval[0].to_numpy(),
                "ci_high": interval[1].to_numpy(),
            }
        )
        table["abs"] = table["coef"].abs()
        self.coefficients_frame = table.sort_values("abs", ascending=False).drop(columns="abs")
        TABLES_DIR.mkdir(parents=True, exist_ok=True)
        self.coefficients_frame.to_csv(
            TABLES_DIR / "coefficients.csv", index=False, float_format="%.4f"
        )
        return self.coefficients_frame.reset_index(drop=True)

    # Строит график фактических оценок против предсказанных на тесте
    def plot(self):
        predicted = np.clip(self._predict(self.test_index), 1, 5)
        actual = self.target.loc[self.test_index].to_numpy()
        groups = [predicted[actual == value] for value in range(1, 6)]
        figure, axes = plt.subplots(figsize=(9.6, 5.8))
        axes.scatter(actual, predicted, s=22, alpha=0.22, color="#4c78a8", linewidths=0, zorder=2)
        axes.boxplot(groups, positions=[1, 2, 3, 4, 5], widths=0.42, showfliers=False, patch_artist=True,
                     medianprops={"color": "black", "linewidth": 1.5},
                     boxprops={"facecolor": (0.75, 0.85, 0.95, 0.22), "edgecolor": "#1f4e79",
                               "linewidth": 1.0, "linestyle": "--"},
                     whiskerprops={"color": "#1f4e79", "linewidth": 1.0, "linestyle": "--"},
                     capprops={"color": "#1f4e79", "linewidth": 1.0}, zorder=3)
        axes.plot([1, 2, 3, 4, 5], [group.mean() for group in groups], "o", color="#c0392b",
                  markersize=6, zorder=4, label="Средний прогноз")
        axes.set_xlim(0.6, 5.4)
        axes.set_ylim(0.6, 5.4)
        axes.set_xticks([1, 2, 3, 4, 5])
        axes.set_yticks([1, 2, 3, 4, 5])
        axes.grid(True, color="#dddddd", linewidth=0.8, zorder=0)
        axes.set_xlabel("Фактическая оценка")
        axes.set_ylabel("Предсказанная оценка")
        axes.legend(frameon=False, fontsize=9, loc="upper left")
        FIGURES_DIR.mkdir(parents=True, exist_ok=True)
        figure.savefig(FIGURES_DIR / "actual_vs_predicted.png", dpi=150, bbox_inches="tight")
        plt.close(figure)
        return self

    # Собирает матрицу признаков: tf-idf текста и индикаторы компании
    def _design(self, frame):
        text = self.vectorizer.transform(frame["review_text"])
        categories = self.encoder.transform(frame[self.FEATURES])
        return sparse.hstack([text, categories]).tocsr()

    # Предсказывает оценку для строк с указанными индексами
    def _predict(self, index):
        return self.model.predict(self._design(self.frame.loc[index]))
