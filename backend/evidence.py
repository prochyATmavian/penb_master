"""Local previews and text extraction; never execute uploaded content."""
import io
import hashlib
import math
import zipfile
import xml.etree.ElementTree as ET
from uuid import uuid4
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener
from pypdf import PdfReader

register_heif_opener(thumbnails=False)
HEIF_SUFFIXES={'.heic','.heif'}
IMAGE_SUFFIXES={'.jpg','.jpeg','.png','.webp'}|HEIF_SUFFIXES
DOCUMENT_SUFFIXES={'.pdf','.txt','.md','.docx'}
MAX_PIXELS=64_000_000


def full_text(path, page=1):
    """Unclipped original text for bounded, resumable reading of long sources."""
    suffix=path.suffix.lower()
    if suffix=='.pdf':
        import fitz
        with fitz.open(path) as pdf:
            if not 1<=page<=len(pdf):raise ValueError('Strana PDF neexistuje.')
            return pdf[page-1].get_text()
    if page!=1:raise ValueError('Textový podklad má jeden textový celek.')
    if suffix in ('.txt','.md'):return path.read_text(encoding='utf-8')
    if suffix=='.docx':
        with zipfile.ZipFile(path) as z:
            info=z.getinfo('word/document.xml')
            if info.file_size>10*1024*1024:raise ValueError('DOCX obsahuje příliš velký textový dokument.')
            root=ET.fromstring(z.read(info))
        ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
        return '\n'.join(''.join(t.text or '' for t in p.findall('.//w:t',ns)) for p in root.findall('.//w:p',ns))
    return ''


def check_image_size(image):
    if image.width*image.height>MAX_PIXELS:
        raise ValueError('Obrázek přesahuje 64 megapixelů.')


def processing_image(path):
    """Full-resolution, upright JPEG for HEIF; never replace the original file.

    Keep camera EXIF and colour profile for photogrammetry. Browser previews
    have their own smaller JPEG and do not carry source metadata.
    """
    if path.suffix.lower() not in HEIF_SUFFIXES:
        return path, {'.jpg':'image/jpeg','.jpeg':'image/jpeg','.png':'image/png','.webp':'image/webp'}[path.suffix.lower()]
    output=path.parent/'processing.jpg'
    if not output.exists():
        temporary=path.parent/f'.processing-{uuid4().hex}.tmp'
        try:
            with Image.open(path) as source:
                check_image_size(source)
                image=ImageOps.exif_transpose(source).convert('RGB')
                options={'exif':image.getexif().tobytes()}
                if image.info.get('icc_profile'):options['icc_profile']=image.info['icc_profile']
                image.save(temporary,'JPEG',quality=95,subsampling=0,**options)
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
    return output,'image/jpeg'


def processing_metadata(path,source_sha256):
    output,mime=processing_image(path)
    with Image.open(output) as image:
        width,height=image.size
    return dict(filename=output.name,mime_type=mime,width=width,height=height,
                sha256=hashlib.sha256(output.read_bytes()).hexdigest(),bytes=output.stat().st_size,
                source_sha256=source_sha256,conversion='Primary HEIF image → upright 8-bit RGB JPEG, quality 95; full resolution')


def describe(path):
    suffix=path.suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        with Image.open(path) as image:
            check_image_size(image)
            image.verify()
        with Image.open(path) as image:
            # HEIF verify() alone does not decode pixels; reject damaged payloads now.
            if suffix in HEIF_SUFFIXES:image.load()
            return {'pages':1,'width':image.width,'height':image.height,'text':'','text_status':'Obrazový podklad: pro posouzení použijte náhled.'}
    if suffix=='.pdf':
        reader=PdfReader(path)
        if reader.is_encrypted: raise ValueError('PDF je zašifrované; nahrajte odemčenou kopii.')
        if not 1<=len(reader.pages)<=300: raise ValueError('PDF musí mít 1–300 stran; nahrajte relevantní výřez.')
        texts=[{'page':i+1,'text':(page.extract_text() or '')[:12000]} for i,page in enumerate(reader.pages)]
        return {'pages':len(texts),'page_texts':texts,'text_status':'Text extrahován z PDF; skenované stránky je nutné posoudit vizuálně.'}
    if suffix=='.docx':
        with zipfile.ZipFile(path) as z:
            info=z.getinfo('word/document.xml')
            if info.file_size>10*1024*1024: raise ValueError('DOCX obsahuje příliš velký textový dokument.')
            root=ET.fromstring(z.read(info))
        ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
        text='\n'.join(''.join(t.text or '' for t in p.findall('.//w:t',ns)) for p in root.findall('.//w:p',ns))
        return {'pages':0,'text':text[:100000],'text_status':'Text z DOCX; tabulky a grafické podklady ověřte v originálu.'}
    if suffix in ('.txt','.md'):
        return {'pages':0,'text':path.read_text(encoding='utf-8')[:100000],'text_status':'Textový podklad.'}
    return {'pages':0,'text':'','text_status':'3D nebo strukturovaný model; použijte import modelu.'}


DETAIL_REGIONS=((0,0,.55,.55),(.45,0,1,.55),(0,.45,.55,1),(.45,.45,1,1))


def preview(path, page=1, *, max_dimension=1800, region=None, rotation=0):
    """Render a bounded view directly from the original, never enlarge a thumbnail.

    Region coordinates refer to the upright full source before optional rotation.
    Overlapping regions let readers inspect small drawing labels without allocating
    a huge raster for the whole sheet. Existing browser previews keep their size.
    """
    if not isinstance(max_dimension,int) or not 256<=max_dimension<=6000:
        raise ValueError('Rozměr náhledu musí být celé číslo od 256 do 6000 pixelů.')
    if rotation not in (0,90,180,270):
        raise ValueError('Otočení musí být 0, 90, 180 nebo 270 stupňů.')
    region=(0,0,1,1) if region is None else region
    if len(region)!=4 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in region):
        raise ValueError('Výřez musí mít čtyři konečné souřadnice.')
    left,top,right,bottom=region
    if not (0<=left<right<=1 and 0<=top<bottom<=1):
        raise ValueError('Výřez musí být [left,top,right,bottom] v rozsahu 0–1.')
    suffix=path.suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        with Image.open(path) as source:
            check_image_size(source)
            image=ImageOps.exif_transpose(source).convert('RGB')
            width,height=image.size
            box=(int(left*width),int(top*height),math.ceil(right*width),math.ceil(bottom*height))
            image=image.crop(box)
            if rotation:image=image.rotate(-rotation,expand=True)
            image.thumbnail((max_dimension,max_dimension),Image.Resampling.LANCZOS)
    elif suffix=='.pdf':
        import fitz
        with fitz.open(path) as pdf:
            if pdf.is_encrypted: raise ValueError('PDF je zašifrované.')
            if not 1<=page<=len(pdf): raise ValueError('Strana PDF neexistuje.')
            sheet=pdf[page-1]
            rect=sheet.rect
            clip=fitz.Rect(rect.x0+left*rect.width,rect.y0+top*rect.height,
                           rect.x0+right*rect.width,rect.y0+bottom*rect.height)
            scale=max_dimension/max(clip.width,clip.height)
            pix=sheet.get_pixmap(matrix=fitz.Matrix(scale,scale),clip=clip,alpha=False)
            image=Image.frombytes('RGB',[pix.width,pix.height],pix.samples)
            if rotation:image=image.rotate(-rotation,expand=True)
    else: raise ValueError('Tento typ podkladu nemá obrazový náhled.')
    output=io.BytesIO();image.save(output,'JPEG',quality=95 if max_dimension>1800 or region!=(0,0,1,1) else 88)
    return output.getvalue()
