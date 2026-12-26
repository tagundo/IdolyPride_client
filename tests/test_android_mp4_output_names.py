"""Run the real name registry of exported videos."""
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "game.qualiarts.idolypride.localserver"
SOURCE = ROOT / "android-server/app/src/main/java" / PACKAGE.replace(".", "/") / "Mp4OutputNames.java"

HARNESS = r'''package game.qualiarts.idolypride.localserver;
public final class OutputNamesHarness {
 static void need(boolean value,String message){if(!value)throw new AssertionError(message);}
 static final class Store implements Mp4OutputNames.Store {String text="";int writes;public String read(){return text;}public void write(String v){text=v;writes++;}}
 static void title(String given,String expected){String made=Mp4OutputNames.fileTitle(given);need(made.equals(expected),given+" -> "+made);}
 public static void main(String[]args){
  title("이별에서 시작되는 이야기","이별에서 시작되는 이야기");title("Do you believe in music?","Do you believe in music");
  title("a/b\\c:d  e","a b c d e");title("..hidden. ","hidden");title("shiny\nshiny\u0007","shiny shiny");title("??","IDOLY PRIDE MV");title("","IDOLY PRIDE MV");
  title("星降る軌跡 \ud83c\udf1f","星降る軌跡 \ud83c\udf1f");
  String cut=Mp4OutputNames.fileTitle("가".repeat(100));need(cut.equals("가".repeat(53)),"a long title is cut between characters: "+cut.length());
  Store store=new Store();Mp4OutputNames names=new Mp4OutputNames(store);
  names.note("../other","x",1,1,1,true);need(store.writes==0&&names.row("../other")==null,"only an export's own name is kept");
  names.note("one","",0,0,0,false);names.note("one","노래\t제목",1920,1080,30,false);
  need(names.row("one").fileName().equals("노래 제목 1920x1080 30fps.mp4")&&!names.row("one").awaitsGallery(),names.row("one").fileName());
  int writes=store.writes;names.note("one","",0,0,0,false);names.note("one","노래 제목",1920,1080,30,false);
  need(store.writes==writes,"an unchanged video is not written again, and an unknown title does not erase a known one");
  names.note("one","노래 제목",1920,1080,30,true);need(names.row("one").awaitsGallery()&&names.row("one").galleryName().isEmpty(),"a video made while the gallery is wanted waits for it");
  names.copied("one","노래 제목 1920x1080 30fps (1).mp4");names.note("one","노래 제목",1920,1080,30,true);
  names=new Mp4OutputNames(store);
  need(!names.row("one").awaitsGallery()&&names.row("one").galleryName().equals("노래 제목 1920x1080 30fps (1).mp4"),"the copy is remembered over a restart");
  names.copied("unknown","x");need(names.row("unknown")==null,"a deleted video gets no row back");
  store.text+="\nbroken\nbad\tx\t1\t1\t\tname";need(new Mp4OutputNames(store).row("bad")==null&&new Mp4OutputNames(store).row("one")!=null,"a damaged row costs only itself");
  for(int at=0;at<300;at++)names.note("many"+at,"t",2,2,30,false);
  need(names.row("one")==null&&names.row("many43")==null&&names.row("many44")!=null&&names.row("many299")!=null,"the oldest rows make room");
  names.forget("many299");need(new Mp4OutputNames(store).row("many299")==null,"a deleted video is forgotten");
  System.out.println("PASS");
 }
}
'''


def test_names_titles_and_gallery_copies(tmp_path):
    harness = tmp_path / "OutputNamesHarness.java"
    harness.write_text(HARNESS)
    built = subprocess.run([shutil.which("javac"), "-J-Xmx128m", "--release", "17", "-encoding", "UTF-8", "-d", str(tmp_path / "out"),
                            str(SOURCE), str(harness)], capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([shutil.which("java"), "-Xmx128m", "-cp", str(tmp_path / "out"), PACKAGE + ".OutputNamesHarness"],
                         capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.strip() == "PASS"
