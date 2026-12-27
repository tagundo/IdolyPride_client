"""Execute platform-independent offline clocks/pixels and AAC probe acceptance on a real JVM."""
from pathlib import Path
import os
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
JAVA = ROOT / "android-unified/src/main/java/game/qualiarts/idolypride/localserver/mp4"


@pytest.fixture(scope="module")
def compiled(tmp_path_factory):
    javac, java = shutil.which("javac"), shutil.which("java")
    if not javac or not java:
        pytest.skip("JDK required")
    folder = tmp_path_factory.mktemp("android-mp4-jvm")
    source = folder / "MathHarness.java"
    source.write_text(r'''
package game.qualiarts.idolypride.localserver.mp4;
import java.util.Arrays;
public final class MathHarness {
  static void equal(long actual,long expected) { if(actual!=expected)throw new AssertionError(actual+" != "+expected); }
  static void rejects(Runnable action) { try { action.run(); } catch(IllegalArgumentException|ArithmeticException expected) { return; } throw new AssertionError("accepted invalid input"); }
  public static void main(String[] args) throws Exception {
    switch(args[0]) {
      case "clocks":
        equal(OfflineMp4Math.timestampUs(30000,30000,1001),1001000000L);
        equal(OfflineMp4Math.timestampUs(1,30000,1001),33366);
        equal(OfflineMp4Math.timestampUs(17280000000L,48000,1),360000000000L);
        equal(OfflineMp4Math.audioBoundary(1,30000,1001,48000),1602);
        // 1602 PCM samples end *after* the fractional first video boundary (1601.6).
        equal(OfflineMp4Math.videoFramesForAudio(1602,30000,1001,48000),2);
        equal(OfflineMp4Math.videoFramesForAudio(1601,30000,1001,48000),1);
        equal(OfflineMp4Math.videoFramesForAudio(44100,60,1,44100),60);
        equal(OfflineMp4Math.videoFramesForAudio(44100,120,1,44100),120);
        for(int frame=1;frame<=120;frame++)if(OfflineMp4Math.timestampUs(frame,120,1)<=OfflineMp4Math.timestampUs(frame-1,120,1))throw new AssertionError("120fps distinct PTS");
        equal(OfflineMp4Math.timestampUs(120,120,1),1000000);
        rejects(()->OfflineMp4Math.timestampUs(Long.MAX_VALUE,1,10000));
        rejects(()->OfflineMp4Math.timestampUs(-1,30,1));
        rejects(()->OfflineMp4Math.audioBoundary(1,0,1,48000));
        rejects(()->OfflineMp4Math.videoFramesForAudio(Long.MAX_VALUE,240,1,1));
        break;
      case "pixels": {
        equal(OfflineMp4Math.pixels(3840,2160),8294400);
        // Frames are staged as I420, so the native maximum 4096 edge needs no memory cap.
        equal(OfflineMp4Math.pixels(4096,3690),15114240);equal(OfflineMp4Math.pixels(4096,4096),16777216);
        rejects(()->OfflineMp4Math.pixels(3841,2160));
        equal(OfflineMp4Math.pixels(7680,4320),33177600);equal(OfflineMp4Math.pixels(4320,7680),33177600);
        rejects(()->OfflineMp4Math.pixels(8194,2160));rejects(()->OfflineMp4Math.pixels(16384,16384));
        byte[] input=new byte[16*16*4],output=new byte[16*16*3/2];
        OfflineMp4Math.rgbaToI420(input,output,16,16);
        for(int i=0;i<256;i++)equal(output[i]&255,16);
        for(int i=256;i<384;i++)equal(output[i]&255,128);
        Arrays.fill(input,(byte)255); OfflineMp4Math.rgbaToI420(input,output,16,16);
        for(int i=0;i<256;i++)equal(output[i]&255,235);
        for(int i=256;i<384;i++)equal(output[i]&255,128);
        for(int i=0;i<input.length;i+=4) { input[i]=(byte)255;input[i+1]=0;input[i+2]=0;input[i+3]=0; }
        OfflineMp4Math.rgbaToI420(input,output,16,16);
        equal(output[0]&255,63);equal(output[256]&255,102);equal(output[320]&255,240);
        // Alpha is excluded and top/bottom rows retain their own luminance.
        for(int y=8;y<16;y++)for(int x=0;x<16;x++) { int p=(y*16+x)*4; input[p]=0;input[p+1]=0;input[p+2]=(byte)255; }
        OfflineMp4Math.rgbaToI420(input,output,16,16);
        equal(output[0]&255,63);equal(output[255]&255,32);equal(output[256+63]&255,240);
        rejects(()->OfflineMp4Math.rgbaToI420(new byte[1],output,16,16));
        // A padded, offset row stride converts exactly like the packed frame.
        java.nio.ByteBuffer padded=java.nio.ByteBuffer.allocateDirect(7+16*72);byte[] strided=new byte[16*16*3/2];
        for(int y=0;y<16;y++)for(int x=0;x<64;x++)padded.put(7+y*72+x,input[y*64+x]);
        padded.position(7);OfflineMp4Math.rgbaToI420(padded,72,strided,16,16);
        if(!Arrays.equals(strided,output))throw new AssertionError("row stride changes conversion");
        final java.nio.ByteBuffer shortRows=padded;
        rejects(()->OfflineMp4Math.rgbaToI420(shortRows,63,strided,16,16));
        break;
      }
      case "pcm":
        equal(OfflineMp4Math.pcm16(-2),-32768);equal(OfflineMp4Math.pcm16(2),32767);
        equal(OfflineMp4Math.pcm16(0),0);equal(OfflineMp4Math.pcm16(0.5f),16384);
        rejects(()->OfflineMp4Math.pcm16(Float.NaN));rejects(()->OfflineMp4Math.pcm16(Float.POSITIVE_INFINITY));
        break;
      default: throw new AssertionError(args[0]);
    }
    System.out.println("PASS "+args[0]);
  }
}
''')
    classes = folder / "classes"
    result = subprocess.run([javac, "-J-Xmx256m", "--release", "17", "-d", str(classes),
                             str(JAVA / "OfflineMp4Math.java"), str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return java, classes


@pytest.mark.parametrize("case", ["clocks", "pixels", "pcm"])
def test_offline_export_math(compiled, case):
    java, classes = compiled
    result = subprocess.run([java, "-Xmx128m", "-cp", str(classes),
                             "game.qualiarts.idolypride.localserver.mp4.MathHarness", case],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"PASS {case}"


def test_android_encoder_compiles_and_configuration_is_strict(tmp_path):
    sdk = Path(os.environ.get("ANDROID_HOME", "/workspace/.setup/android-sdk"))
    jar = sdk / "platforms/android-34/android.jar"
    javac, java = shutil.which("javac"), shutil.which("java")
    if not jar.is_file() or not javac or not java:
        pytest.skip("SDK34 and JDK required")
    harness = tmp_path / "ConfigHarness.java"
    harness.write_text(r'''
package game.qualiarts.idolypride.localserver.mp4;
import java.io.*;
public final class ConfigHarness {
  interface Checked { void run() throws Exception; }
  static void rejects(Checked c) throws Exception { try { c.run(); } catch(IllegalArgumentException|IOException expected) { return; } throw new AssertionError("accepted invalid config"); }
  static OfflineMp4Encoder.Config config(File dir,int num,int den,long frames) throws Exception {
    return new OfflineMp4Encoder.Config(16,16,num,den,1000000,48000,2,48000,frames,
      new File(dir,"audio.f32").toString(),new File(dir,"partial.mp4").toString(),new File(dir,"final.mp4").toString(),1);
  }
  public static void main(String[] args)throws Exception {
    File dir=new File(args[0]);dir.mkdirs();
    try(RandomAccessFile f=new RandomAccessFile(new File(dir,"audio.f32"),"rw")) { f.setLength(48000*2*4); }
    config(dir,30,1,30);config(dir,120,1,120);
    rejects(()->config(dir,30,1,29));rejects(()->config(dir,30,1,31));rejects(()->config(dir,300,1,300));
    new File(dir,"final.mp4").createNewFile();rejects(()->config(dir,30,1,30));new File(dir,"final.mp4").delete();
    new File(dir,"partial.mp4").createNewFile();rejects(()->config(dir,30,1,30));new File(dir,"partial.mp4").delete();
    try(RandomAccessFile f=new RandomAccessFile(new File(dir,"audio.f32"),"rw")) { f.setLength(100); }
    rejects(()->config(dir,30,1,30));
    short[] decoded=new short[60000];decoded[4096+2048]=20000;decoded[20480+2048]=-15000;
    if(AacPrimingProbe.measuredDelay(decoded,decoded.length)!=2048)throw new AssertionError("delay");
    decoded[20480+2048]=0;decoded[20480+2049]=-15000;
    rejects(()->AacPrimingProbe.measuredDelay(decoded,decoded.length));
    rejects(()->AacPrimingProbe.measuredDelay(new short[10],10));
    System.out.println("PASS config");
  }
}
''')
    classes = tmp_path / "classes"
    result = subprocess.run([javac, "-J-Xmx256m", "--release", "17", "-cp", str(jar), "-d", str(classes),
                             *map(str, sorted(JAVA.glob("*.java"))), str(harness)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    result = subprocess.run([java, "-Xmx128m", "-cp", os.pathsep.join([str(classes), str(jar)]),
                             "game.qualiarts.idolypride.localserver.mp4.ConfigHarness", str(tmp_path / "files")],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "PASS config"


def test_native_i420_conversion_is_bit_identical_to_java(tmp_path):
    """The native producer (mp4_android_encoder.hpp) must equal OfflineMp4Math.rgbaToI420 byte for byte."""
    javac, java, cxx = shutil.which("javac"), shutil.which("java"), shutil.which("g++") or shutil.which("c++")
    if not javac or not java or not cxx:
        pytest.skip("JDK and C++ compiler required")
    import random
    rng = random.Random(1123)
    # Above two megapixels, so the production four-band parallel path runs too.
    width, height, row = 1922, 1090, 1922 * 4 + 20
    frame = bytearray(rng.randbytes(row * height))
    # Cover every transfer-table entry in each colour channel and the clamps.
    for value in range(256):
        y, x = divmod(value, width)
        offset = y * row + x * 4
        frame[offset:offset + 4] = bytes([value, 255 - value, value, rng.getrandbits(8)])
    (tmp_path / "rgba.bin").write_bytes(bytes(frame))
    harness = tmp_path / "ParityHarness.java"
    harness.write_text(r'''
package game.qualiarts.idolypride.localserver.mp4;
import java.nio.file.*;
public final class ParityHarness {
  public static void main(String[] a) throws Exception {
    byte[] raw=Files.readAllBytes(Paths.get(a[0]));int w=Integer.parseInt(a[2]),h=Integer.parseInt(a[3]),row=Integer.parseInt(a[4]);
    java.nio.ByteBuffer rgba=java.nio.ByteBuffer.allocateDirect(raw.length);rgba.put(raw);rgba.position(0);
    byte[] out=new byte[w*h*3/2];OfflineMp4Math.rgbaToI420(rgba,row,out,w,h);Files.write(Paths.get(a[1]),out);
  }
}
''')
    classes = tmp_path / "classes"
    built = subprocess.run([javac, "-J-Xmx256m", "--release", "17", "-d", str(classes),
                            str(JAVA / "OfflineMp4Math.java"), str(harness)], capture_output=True, text=True)
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([java, "-Xmx128m", "-cp", str(classes), "game.qualiarts.idolypride.localserver.mp4.ParityHarness",
                          str(tmp_path / "rgba.bin"), str(tmp_path / "java.bin"), str(width), str(height), str(row)],
                         capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    native = tmp_path / "parity.cpp"
    native.write_text(r'''
#include "mp4_android_encoder.hpp"
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
int main(int argc,char**argv){if(argc!=6)return 1;
  const unsigned w=std::atoi(argv[3]),h=std::atoi(argv[4]);const size_t row=std::atoi(argv[5]);
  std::vector<uint8_t> rgba(row*h),out(idoly_mp4_i420::bytes(w,h));
  FILE*in=std::fopen(argv[1],"rb");if(!in||std::fread(rgba.data(),1,rgba.size(),in)!=rgba.size())return 2;std::fclose(in);
  if(!idoly_mp4_i420::from_rgba(rgba.data(),row,w,h,out.data(),out.size()))return 3;
  std::vector<uint8_t> parallel(out.size());
  if(!idoly_mp4_i420::from_rgba_parallel(rgba.data(),row,w,h,parallel.data(),parallel.size())||parallel!=out)return 6;
  if(idoly_mp4_i420::from_rgba(rgba.data(),w*4-1,w,h,out.data(),out.size())||idoly_mp4_i420::from_rgba(rgba.data(),row,w,h,out.data(),out.size()-1)
     ||idoly_mp4_i420::from_rgba(rgba.data(),row,w+1,h,out.data(),out.size()))return 4;
  // Straight from the GPU's buffer into a codec's planes: either row order, chroma apart or in pairs of either order.
  for(int up=0;up<2;++up)for(int kind=0;kind<3;++kind){
    std::vector<uint8_t> source(rgba);if(up)for(unsigned y=0;y<h;++y)std::copy_n(&rgba[row*y],row,&source[row*(h-1-y)]);
    const size_t gap=kind?w+30:w,chroma=kind?w+30:w/2;std::vector<uint8_t> image(gap*h+(w+30)*h+2,7);
    idoly_mp4_i420::Planes p;p.y=image.data();p.y_row=gap;p.uv_row=chroma;p.uv_pixel=kind?2:1;
    uint8_t*const after=image.data()+gap*h;p.u=kind==2?after+1:after;p.v=kind==0?after+chroma*(h/2):kind==1?after+1:after;
    idoly_mp4_i420::Bands bands;for(int again=0;again<2;++again)bands.convert({source.data(),row,w,h,up!=0},p);
    const uint8_t*const u=out.data()+size_t(w)*h,*const v=u+size_t(w)*h/4;
    for(unsigned y=0;y<h;++y){if(std::memcmp(p.y+y*gap,&out[size_t(y)*w],w))return 7;for(size_t x=w;x<gap;++x)if(p.y[y*gap+x]!=7)return 8;}
    for(unsigned y=0;y<h/2;++y)for(unsigned x=0;x<w/2;++x)if(p.u[y*chroma+x*p.uv_pixel]!=u[size_t(y)*(w/2)+x]||p.v[y*chroma+x*p.uv_pixel]!=v[size_t(y)*(w/2)+x])return 9;
  }
  FILE*o=std::fopen(argv[2],"wb");if(!o||std::fwrite(out.data(),1,out.size(),o)!=out.size())return 5;std::fclose(o);return 0;
}
''')
    binary = tmp_path / "parity"
    root = Path(__file__).resolve().parents[1]
    include = Path(javac).resolve().parents[1] / "include"
    if not (include / "jni.h").is_file():
        pytest.skip("JDK JNI development headers required")
    built = subprocess.run([cxx, "-std=c++17", "-O2", "-pthread", "-Wall", "-Wextra", "-Werror", "-I", str(include),
                            "-I", str(include / "linux"), "-I", str(root / "client-presentation/native"),
                            str(native), "-o", str(binary)], capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([str(binary), str(tmp_path / "rgba.bin"), str(tmp_path / "cpp.bin"), str(width), str(height), str(row)],
                         capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    assert (tmp_path / "cpp.bin").read_bytes() == (tmp_path / "java.bin").read_bytes()
    # Phones run the vector code. Where the tools for it exist, the same program checks that as well.
    cross, emulator = shutil.which("aarch64-linux-gnu-g++"), shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
    if cross and emulator:
        built = subprocess.run([cross, "-std=c++17", "-O2", "-static", "-pthread", "-Wall", "-Wextra", "-Werror", "-I", str(include),
                                "-I", str(include / "linux"), "-I", str(root / "client-presentation/native"),
                                str(native), "-o", str(binary) + "-arm"], capture_output=True, text=True, timeout=90)
        assert built.returncode == 0, built.stderr
        ran = subprocess.run([emulator, str(binary) + "-arm", str(tmp_path / "rgba.bin"), str(tmp_path / "arm.bin"), str(width), str(height), str(row)],
                             capture_output=True, text=True, timeout=90)
        assert ran.returncode == 0, (ran.returncode, ran.stderr)
        assert (tmp_path / "arm.bin").read_bytes() == (tmp_path / "java.bin").read_bytes()
