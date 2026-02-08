"""
Gemini PDF OCR処理モジュール
Gemini APIを使用してPDFファイルのOCR処理を行う

2つの処理モード:
1. ページ別処理: PDFを画像に変換し、各ページをGemini APIで処理（詳細な結果）
2. ダイレクト処理: PDFを直接Gemini APIに送信（高速だが大きなファイルには不向き）
"""
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional
from PIL import Image

from .pdf_processor import PDFProcessor
from .gemini_ocr_handler import GeminiOCRHandler

logger = logging.getLogger(__name__)

# ダイレクトPDF処理の最大ファイルサイズ (20MB)
MAX_DIRECT_PDF_SIZE = 20 * 1024 * 1024


class GeminiPDFProcessor:
    """Gemini APIを使用したPDF OCR処理クラス"""

    def __init__(self, dpi: int = 300,
                 api_key: Optional[str] = None,
                 model_name: str = "gemini-2.0-flash",
                 structured: bool = False,
                 use_direct_pdf: bool = True):
        """
        初期化

        Args:
            dpi: PDF変換時の解像度（ページ別処理時）
            api_key: Gemini API キー
            model_name: 使用するモデル名
            structured: 構造化抽出モードを使用するか
            use_direct_pdf: PDFを直接Geminiに送信するモード（True推奨）
        """
        self.pdf_processor = PDFProcessor(dpi=dpi)
        self.gemini_handler = GeminiOCRHandler(
            api_key=api_key,
            model_name=model_name,
            structured=structured
        )
        self.dpi = dpi
        self.use_direct_pdf = use_direct_pdf

    def process_pdf(self, pdf_path: Path,
                    save_images: bool = False,
                    output_dir: Optional[Path] = None) -> Dict[str, Any]:
        """
        PDFファイルをGemini APIでOCR処理

        Args:
            pdf_path: PDFファイルのパス
            save_images: 変換した画像を保存するか
            output_dir: 画像保存先ディレクトリ

        Returns:
            OCR結果の辞書
        """
        file_size = pdf_path.stat().st_size

        # ダイレクトPDF処理を試行
        if self.use_direct_pdf and file_size <= MAX_DIRECT_PDF_SIZE:
            try:
                return self._process_pdf_direct(pdf_path)
            except Exception as e:
                logger.warning(f"ダイレクトPDF処理に失敗、ページ別処理にフォールバック: {e}")

        # ページ別処理
        return self._process_pdf_by_pages(pdf_path, save_images, output_dir)

    def _process_pdf_direct(self, pdf_path: Path) -> Dict[str, Any]:
        """
        PDFを直接Gemini APIに送信して処理

        Args:
            pdf_path: PDFファイルのパス

        Returns:
            OCR結果の辞書
        """
        logger.info(f"Gemini ダイレクトPDF処理開始: {pdf_path}")

        with open(pdf_path, 'rb') as f:
            pdf_bytes = f.read()

        ocr_result = self.gemini_handler.extract_text_from_pdf_bytes(pdf_bytes)

        results = {
            'file_path': str(pdf_path),
            'file_name': pdf_path.name,
            'total_pages': 0,  # ダイレクト処理ではページ数は推定
            'pages': [{
                'page_number': 1,
                'text': ocr_result['full_text'],
                'confidence': 0.95,  # Geminiの精度は概して高い
                'is_vertical': self.gemini_handler.detect_vertical_text(ocr_result),
                'blocks': []
            }],
            'full_text': ocr_result['full_text'],
            'ocr_engine': 'gemini',
            'model': ocr_result.get('model', ''),
            'gemini_metadata': ocr_result.get('gemini_metadata', {})
        }

        logger.info(f"Gemini ダイレクトPDF処理完了: {len(results['full_text'])} 文字")
        return results

    def _process_pdf_by_pages(self, pdf_path: Path,
                               save_images: bool = False,
                               output_dir: Optional[Path] = None) -> Dict[str, Any]:
        """
        PDFをページごとに画像変換してGemini APIで処理

        Args:
            pdf_path: PDFファイルのパス
            save_images: 変換した画像を保存するか
            output_dir: 画像保存先ディレクトリ

        Returns:
            OCR結果の辞書
        """
        try:
            logger.info(f"Gemini ページ別PDF処理開始: {pdf_path}")

            # PDFを画像に変換
            images = self.pdf_processor.convert_pdf_to_images(pdf_path)

            # 画像を保存（オプション）
            if save_images and output_dir:
                self._save_images(images, output_dir, pdf_path.stem)

            results = {
                'file_path': str(pdf_path),
                'file_name': pdf_path.name,
                'total_pages': len(images),
                'pages': [],
                'full_text': '',
                'ocr_engine': 'gemini',
                'model': self.gemini_handler.model_name
            }

            all_text = []

            for i, image in enumerate(images, 1):
                logger.info(f"ページ {i}/{len(images)} をGemini OCR処理中...")

                # Geminiにはカラー画像をそのまま送る（前処理不要）
                # Geminiは画像理解が優れているため、前処理はかえって精度を下げる可能性がある
                ocr_result = self.gemini_handler.extract_text_from_image(
                    image,
                    language_hints=['ja']
                )

                page_result = {
                    'page_number': i,
                    'text': ocr_result['full_text'],
                    'confidence': 0.95,
                    'is_vertical': self.gemini_handler.detect_vertical_text(ocr_result),
                    'blocks': ocr_result.get('blocks', [])
                }

                results['pages'].append(page_result)
                all_text.append(f"=== ページ {i} ===\n{ocr_result['full_text']}")

            results['full_text'] = '\n\n'.join(all_text)

            logger.info(f"Gemini PDF処理完了: 総文字数 {len(results['full_text'])}")
            return results

        except Exception as e:
            logger.error(f"Gemini PDF処理エラー: {e}")
            raise

    def process_pdf_to_text(self, pdf_path: Path) -> str:
        """
        PDFファイルをテキストに変換（シンプル版）

        Args:
            pdf_path: PDFファイルのパス

        Returns:
            抽出されたテキスト
        """
        results = self.process_pdf(pdf_path)
        return results['full_text']

    def _save_images(self, images: List[Image.Image], output_dir: Path, prefix: str):
        """
        画像を保存

        Args:
            images: 画像リスト
            output_dir: 保存先ディレクトリ
            prefix: ファイル名のプレフィックス
        """
        output_dir.mkdir(parents=True, exist_ok=True)

        for i, image in enumerate(images, 1):
            output_path = output_dir / f"{prefix}_page_{i:02d}.png"
            image.save(output_path)
            logger.info(f"画像を保存: {output_path}")
