"""
Gemini API OCR処理モジュール
Google Gemini APIのビジョン機能を使用して高精度なテキスト抽出を行う
"""
import logging
import os
import base64
import io
import time
from typing import List, Dict, Any, Optional
from pathlib import Path
from PIL import Image

logger = logging.getLogger(__name__)


class GeminiOCRHandler:
    """Google Gemini APIを使用したOCR処理クラス

    Gemini APIのマルチモーダル機能を活用し、
    入試問題PDF（縦書き含む）のOCR精度を向上させる。
    """

    # デフォルトのプロンプト（入試問題に最適化）
    DEFAULT_OCR_PROMPT = """この画像は日本の中学入試・高校入試の国語の問題用紙です。
画像に含まれるすべてのテキストを正確に文字起こししてください。

以下のルールに従ってください：
1. 縦書きの場合は、右の列から左の列の順に読み取ってください
2. 問題番号（問一、問二、（1）、（2）など）は正確に記載してください
3. 選択肢（ア、イ、ウ、エ、オなど）も正確に記載してください
4. ルビ（ふりがな）がある場合は、漢字の後に（）で記載してください
5. 傍線部は「___」で示してください
6. 漢字、句読点、記号は原文のまま正確に記載してください
7. 段落の区切りは改行で表現してください
8. 著者名や作品名が記載されている場合は正確に記載してください
9. 注釈がある場合も正確に記載してください
10. 文字が不鮮明な場合は、前後の文脈から最も適切な文字を推測してください

テキストのみを出力し、説明や補足は不要です。"""

    # 構造化抽出用のプロンプト
    STRUCTURED_OCR_PROMPT = """この画像は日本の中学入試の国語の問題用紙です。
画像からテキストを抽出し、以下の構造で出力してください。

【テキスト全文】
（画像内のすべてのテキストを正確に文字起こし。縦書きの場合は右列→左列の順）

【検出情報】
- 文書形式: （縦書き/横書き）
- 大問番号: （検出された大問番号をカンマ区切り）
- 著者名: （検出された場合）
- 作品名: （検出された場合）
- 設問数: （検出された設問の数）

ルール：
1. 問題番号、選択肢は正確に記載
2. ルビは漢字の後に（）で記載
3. 傍線部は「___」で示す
4. 不鮮明な文字は前後の文脈から推測"""

    def __init__(self, api_key: Optional[str] = None,
                 model_name: str = "gemini-2.0-flash",
                 structured: bool = False):
        """
        初期化

        Args:
            api_key: Gemini API キー（省略時は環境変数 GEMINI_API_KEY を使用）
            model_name: 使用するモデル名
            structured: 構造化抽出モードを使用するか
        """
        self.api_key = api_key or os.getenv('GEMINI_API_KEY') or os.getenv('GOOGLE_API_KEY')
        if not self.api_key:
            raise ValueError(
                "Gemini API キーが設定されていません。\n"
                "環境変数 GEMINI_API_KEY を設定するか、"
                "引数 api_key にAPIキーを指定してください。\n"
                "APIキーは https://aistudio.google.com/apikey で取得できます。"
            )

        self.model_name = model_name
        self.structured = structured
        self._init_client()

    def _init_client(self):
        """Gemini クライアントを初期化"""
        try:
            from google import genai

            self.client = genai.Client(api_key=self.api_key)
            logger.info(f"Gemini クライアント初期化完了 (モデル: {self.model_name})")
        except ImportError:
            raise ImportError(
                "google-genai パッケージがインストールされていません。\n"
                "pip install google-genai でインストールしてください。"
            )

    def extract_text_from_image(self, image: Image.Image,
                                language_hints: List[str] = ['ja'],
                                custom_prompt: Optional[str] = None) -> Dict[str, Any]:
        """
        画像からテキストを抽出

        Args:
            image: PIL Image
            language_hints: 言語ヒント（互換性のため。Geminiでは内部的に自動判定）
            custom_prompt: カスタムプロンプト（省略時はデフォルト使用）

        Returns:
            OCR結果の辞書（OCRHandlerと互換性のある形式）
        """
        from google import genai
        from google.genai import types

        # プロンプトを選択
        if custom_prompt:
            prompt = custom_prompt
        elif self.structured:
            prompt = self.STRUCTURED_OCR_PROMPT
        else:
            prompt = self.DEFAULT_OCR_PROMPT

        # PIL ImageをバイトデータとPNG形式に変換
        byte_io = io.BytesIO()
        # Geminiにはカラー画像を送る（グレースケール変換前の画像が望ましい）
        if image.mode == 'L':
            image = image.convert('RGB')
        image.save(byte_io, format='PNG')
        image_bytes = byte_io.getvalue()

        try:
            # Gemini API呼び出し
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=[
                    types.Content(
                        role="user",
                        parts=[
                            types.Part.from_bytes(
                                data=image_bytes,
                                mime_type="image/png"
                            ),
                            types.Part.from_text(text=prompt),
                        ]
                    )
                ],
                config=types.GenerateContentConfig(
                    temperature=0.1,
                    max_output_tokens=8192,
                ),
            )

            extracted_text = response.text if response.text else ""

            # 構造化モードの場合、テキスト部分を抽出
            if self.structured and '【テキスト全文】' in extracted_text:
                full_text, metadata = self._parse_structured_response(extracted_text)
            else:
                full_text = extracted_text
                metadata = {}

            # OCRHandlerと互換性のある形式で返す
            result = {
                'full_text': full_text,
                'pages': [],
                'blocks': [],
                'paragraphs': [],
                'words': [],
                'symbols': [],
                'gemini_metadata': metadata,
                'ocr_engine': 'gemini',
                'model': self.model_name
            }

            return result

        except Exception as e:
            logger.error(f"Gemini OCR処理エラー: {e}")
            raise

    def extract_text_from_pdf_bytes(self, pdf_bytes: bytes,
                                     custom_prompt: Optional[str] = None) -> Dict[str, Any]:
        """
        PDFバイトデータから直接テキストを抽出（Geminiのネイティブ PDF処理）

        Args:
            pdf_bytes: PDFファイルのバイトデータ
            custom_prompt: カスタムプロンプト

        Returns:
            OCR結果の辞書
        """
        from google import genai
        from google.genai import types

        prompt = custom_prompt or self.DEFAULT_OCR_PROMPT

        try:
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=[
                    types.Content(
                        role="user",
                        parts=[
                            types.Part.from_bytes(
                                data=pdf_bytes,
                                mime_type="application/pdf"
                            ),
                            types.Part.from_text(text=prompt),
                        ]
                    )
                ],
                config=types.GenerateContentConfig(
                    temperature=0.1,
                    max_output_tokens=8192,
                ),
            )

            extracted_text = response.text if response.text else ""

            if self.structured and '【テキスト全文】' in extracted_text:
                full_text, metadata = self._parse_structured_response(extracted_text)
            else:
                full_text = extracted_text
                metadata = {}

            result = {
                'full_text': full_text,
                'pages': [],
                'blocks': [],
                'paragraphs': [],
                'words': [],
                'symbols': [],
                'gemini_metadata': metadata,
                'ocr_engine': 'gemini',
                'model': self.model_name
            }

            return result

        except Exception as e:
            logger.error(f"Gemini PDF OCR処理エラー: {e}")
            raise

    def _parse_structured_response(self, response_text: str) -> tuple:
        """
        構造化レスポンスを解析

        Args:
            response_text: Geminiの構造化レスポンス

        Returns:
            (テキスト全文, メタデータ辞書) のタプル
        """
        full_text = ""
        metadata = {}

        # テキスト全文を抽出
        if '【テキスト全文】' in response_text:
            parts = response_text.split('【テキスト全文】', 1)
            if len(parts) > 1:
                text_part = parts[1]
                if '【検出情報】' in text_part:
                    full_text = text_part.split('【検出情報】')[0].strip()
                    info_part = text_part.split('【検出情報】')[1].strip()
                    metadata = self._parse_detection_info(info_part)
                else:
                    full_text = text_part.strip()
        else:
            full_text = response_text

        return full_text, metadata

    def _parse_detection_info(self, info_text: str) -> Dict[str, Any]:
        """
        検出情報を解析

        Args:
            info_text: 検出情報テキスト

        Returns:
            メタデータ辞書
        """
        metadata = {}

        for line in info_text.split('\n'):
            line = line.strip().lstrip('- ')
            if ':' in line or '：' in line:
                # 全角/半角コロンに対応
                separator = '：' if '：' in line else ':'
                key, value = line.split(separator, 1)
                key = key.strip()
                value = value.strip()

                if key == '文書形式':
                    metadata['text_direction'] = 'vertical' if '縦' in value else 'horizontal'
                elif key == '大問番号':
                    metadata['section_numbers'] = [s.strip() for s in value.split('、')]
                elif key == '著者名':
                    metadata['author'] = value if value != '（なし）' else None
                elif key == '作品名':
                    metadata['title'] = value if value != '（なし）' else None
                elif key == '設問数':
                    try:
                        metadata['question_count'] = int(''.join(c for c in value if c.isdigit()))
                    except ValueError:
                        pass

        return metadata

    def detect_vertical_text(self, ocr_result: Dict[str, Any]) -> bool:
        """
        縦書きテキストかどうかを検出（互換性メソッド）

        Args:
            ocr_result: OCR結果

        Returns:
            縦書きの場合True
        """
        # Geminiの構造化レスポンスにメタデータがある場合
        metadata = ocr_result.get('gemini_metadata', {})
        if 'text_direction' in metadata:
            return metadata['text_direction'] == 'vertical'

        # テキスト内容から推測
        text = ocr_result.get('full_text', '')
        # 入試問題は通常縦書き
        if any(marker in text for marker in ['問一', '問二', '問三', '大問']):
            return True
        return False
