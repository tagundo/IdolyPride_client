"""Open six ended banners again in the condition table that the game reads.

The game hides a banner by the period in its own copy of the masters, so a list
from the server alone cannot bring one back. This module writes a second copy of
the installed Condition pack, in which the periods of the six memorial banners
of 2026-10-30 are unbounded, and a master tag that names the copy. Every other
row and pack stays as it is, and the installed files are never changed.

The pack is encrypted, so the five changed pages are frozen here instead of being
made on a phone. They fit exactly one pack. With any other pack, or when the copy
cannot be written, the game keeps the original tag and the server does not list
the banners. docs/gift-and-ticket-gacha.md explains how the pages are made.
"""
from __future__ import annotations

import base64
from contextlib import suppress
import hashlib
import json
import os
from pathlib import Path
import stat

# The one list of reopened conditions, for the game and for the server.
REOPENED = frozenset("cd-time-gacha-" + banner for banner in (
    "normal-26-1030-01", "limited-26-1030-01", "limited-26-1030-02",
    "birthday-26-1030-01", "fes-26-1030-01", "link-26-1030-01"))
TABLE = "Condition"
PACK_BYTES, PAGE_BYTES = 5_877_760, 4096
ORIGINAL_SHA256 = "5185af644a44a5a41262ed4d5cedb6cfc4d1e8f1a6b2c9eb207e1b6ed7a9bf22"
PATCHED_SHA256 = "fdb86bf1ee5c7ef3fe10f91f57a0ac65b62aef8a298a8b3c368fd5cc24614af9"
# The game names its downloads by URL and compares only sizes, and the size stays the
# same. A changed copy therefore always needs another name.
_PREFIX = "reopened-conditions-"
PACK_NAME = _PREFIX + PATCHED_SHA256[:24] + ".db"
TAG_NAME = "active-reopened-master-tag.json"
_MAX_TAG = 512 * 1024


def reopen_conditions(master_tag, pack_dir, facts) -> Path:
    """The tag to serve: with the patched pack and ``facts`` filled, or ``master_tag`` itself."""
    path = Path(master_tag)
    try:
        patched = _patched_tag(json.loads(_read(path, _MAX_TAG).decode("utf-8")), Path(pack_dir))
        destination = path.with_name(TAG_NAME)
        _replace(destination, json.dumps(patched, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    except (OSError, ValueError, KeyError, TypeError):
        return path
    facts.reopened_conditions = REOPENED
    return destination


def _patched_tag(tag, pack_dir):
    """A copy of the tag whose Condition entry names the patched pack, which then exists."""
    packs = tag["masterTagPacks"]
    found = [index for index, pack in enumerate(packs) if pack["type"] == TABLE]
    if len(found) != 1 or type(tag["version"]) is not str or not tag["version"]:
        raise ValueError("Unexpected master tag")
    entry = packs[found[0]]
    name = entry["fileName"]
    if type(name) is not str or Path(name).name != name or entry["fileSize"] != PACK_BYTES:
        raise ValueError("Unexpected Condition pack")
    _install(pack_dir / name, pack_dir / PACK_NAME)
    # assets.prepare_master_tag writes every download address; an empty one can never reach another server.
    packs = [*packs]
    packs[found[0]] = {**entry, "fileName": PACK_NAME, "downloadUrl": ""}
    version = hashlib.sha256((tag["version"] + "\0" + PATCHED_SHA256).encode("utf-8")).hexdigest()
    return {**tag, "version": "reopened-conditions-v1-" + version, "masterTagPacks": packs}


def _install(original, copy):
    """Write the patched copy, unless the right one is already there."""
    raw = _read(original, PACK_BYTES)
    if _sha256(raw) != ORIGINAL_SHA256:
        raise ValueError("Another Condition pack is installed")
    try:
        if _sha256(_read(copy, PACK_BYTES)) == PATCHED_SHA256:
            return
    except (OSError, ValueError):
        pass  # Missing or too long. _replace refuses anything that is not a file.
    raw = bytearray(raw)
    for number, text in _PAGES.items():
        page = base64.b85decode(text.replace("\n", ""))
        raw[number * PAGE_BYTES:(number + 1) * PAGE_BYTES] = page
    if _sha256(raw) != PATCHED_SHA256:
        raise ValueError("The Condition patch is damaged")
    _replace(copy, raw)
    for older in copy.parent.glob(_PREFIX + "*.db"):  # Of an app version with another list of banners.
        if older != copy:
            with suppress(OSError):
                older.unlink()


def _read(path, limit):
    """All bytes of a regular file of at most ``limit`` bytes; one more byte reads as too large."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Not a regular file")
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Unexpected file size")
    return raw


def _replace(path, raw):
    """Write a file completely or not at all; a leftover of a stopped start is overwritten."""
    if os.path.lexists(path) and not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Not a regular file")
    partial = path.with_name("." + path.name + ".part")
    try:
        with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(partial, path)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise


def _sha256(raw):
    return hashlib.sha256(raw).hexdigest()


# Page number: the whole encrypted page in base85.
_PAGES = {
    0: """
t_NoL`gVCtrSEL@g~REOfoPVf*OEeu$<~&+z$pr7B)@#m7lDEGbN1Ypv<ZmF?gV6)m@Rg+qlL$+z^^o&V*u&qyjH(lU^HMXbESY-A?@rsd4zT6%`za&x
lw1&P5Uif%9x*ST>%t81@eWmd^&JABvh2(DU>8HwRUetQSb?T$vkz(&i5Lku`W8LPs(=89v^1l>-;r8HX5gh;nWYC4FX>}3Nuz{g>V&Ie|zeL6<zo;Vz
2zrS6q?kjP?zHe);@a6{{i&+mHwl&7xd5LTZ(Lalo&n)&@tY&{iBr|6P$ML%~~Bcta4k_sscm8lz>ZCZ%vuut*kyGU3fCB4B!)=RI`Nb@LTeXt5Ljv#n
b_&NJ#nk_Oq*z0d~I(ny_kIszd)`12Dy%nuwytKt{_?&NQw@de?o<jAHLt2RJz-{AMV_cq&y4B|!``yqRzT=YHD5+EV4%oZc73?O<FzrUO3<V!>BjiAc
Z&TjvEi6*W}T%1__C7h-}RCYqH$#-iH*m3)ozh`ZK$o~ov(hlQ=Vf+Q(op*u+I9h05CD~QQBITWw4LkCHx~W&!!7F1aIqB<CpQ7G^Tq#krHl*C>XgP9F
z&49Y0$EBP%%WD>k&?40YSM|Utu#p-Bd#whh>hi*>MNA^|J!N4z2D&lROw+!x?+vOfaP(wmGq~7CtR`SOdB8B@(s+~;a#CXOUG#hSc|ozhhf-3i<%PW#
M*ydoCO7=9eRKhkCan|dok@ya!_jd!2Ywh)%klpuBh-dn4unAwT$f^XLibC=P1H`k;(G2HD-01>hwu#o0sGyL&;++qA{h$<~nXH_Na}W-(z1@GqbAFhm
jwroHKAO-0fSQZNhE+Xx%B8tyk82QovQ4VXfed6pt_i!to=7hvK>rmnOoC6@b*~1fi(O3FYWMyYpZ-D%px5(<YB$q^cj)qsheU3dQFdnHHAMxwjM0052
Sc)utLC#Fo3N3<0$lxT@o0XXDKN#bgmQ_$x~*5ow0$nQWaSR@$W@A+iU9=`%0m1Q)fZmg4TRu(0yZ`PE$eDd1DP%SWrowAeToqp%HH7ldnIAZQx;bxcw
0NNZ(v7`;zvC`0Dl3n^3wH9VOPBj+9v<hR+1J}Nle8Iy$+4J!Oh@tmtvmMJG5DG?tn_^3EgTEU_5^%ym3_cBfcMBI4@i$H?rvL54`AHK^UY?fzA)aefq
^X}HholL2K;c9g_%n|t^y9890^)8musO3OZxzf+X8TnX-hTg?y`ZdA=jnq(X!tBtXH6&gLECmUy|KUl}Dzr-}oz&)qi2@blO<0~?LyugHP@t#F6@P)aE
O;TCMl)_}TGAv;&QU~@->S~D|M<+Gm6i3kAW0)*yB15HS)fb{z_u!M!+|a*&Z&uD0%>&_2?1S}Qtv=s?aj`+LZ8v^LJEk0=H>}RK$zKVjep1#@|JaP@9
ALHBD=$3#pitD!heq$F%3aPhCIUZRzOrsW}YO=_*^zP(WQ%b+Q7Z%y0>8nbx@%Ze8Y6>X^6VAJGRU;KBoy+8L88!+ow|jN@|Z_RV;h9`V$dl=fF?bbbp
X}Ih><=z#DR{GFY;3<$CG7hV}Ml)6M}y=#0#tRVe4LxqUq+>a)c#?wK56M5|VF%i!lE7U(W0-eLj=QlV9yEsi_IRPxR|bpvQS%on{U<hGz<07-HWJb*H
Mt#ytVJvFcK7ouBhvTaEnpc#eGRp^ZuZr#BypHwLi?f)5rBJzefKd*psBd4S;EGjRWvD9KgJ1P@Kzi#D2?>n+?Xbl$s60f~>^WRV)RS+@k+I+je?XBw&
PgbLH33ny*0aBV@DU>X+ugx9lu#j%c2fISUL3Dv)CW@nf06<{kEuWeh4%kNbbO#nqHMv%N{kn$ve`1OnZ-?Q^LFLZNOZVDgoxnm9ELDE<d(X|L`wpD~5
XotmDG$8MW|t^76Vb0{KRkpO<f<UwnYv(S#f@*6ff9GK)7#AfGo;MGF%6M-PpFPgZl#bqpIIq?J)u45=U#521xP7@EHQzQYPWUK1lTeVih7Y%KY&9<nK
jxTOmF98wxeNBE*lEeH7`Qf)Z1hNtIhzfQF|&oPxd?dMW?lxB#y1?^$a(?N<obk%%M3h^y$=GOBYN6Fz#_WuDh_vurCKXM7zPVgQ8MYPJJH--Oz9v>q)
l1<hn}9D^*~eUyRX;@9?S^CGxP6;NlR70zG_R*(~taKI`F}QrrrdHNq^cI!g}GW(PnO_iMs6T({QnA6Ex`T7boPsv{##z0@I!eithBj%T5mC>=@PsD(T
Yu{z`THw&C`0_6=aa-Y>;4@o0mD&l1%hmqm49WHm6zkKRdJr%FD`y63eL68<3Q_Emkd^^ca2e6q3A0~q!FA3St5gP3xwR3T=YVm7F?yKx<Ej3l3HPcT^
y)>;pYL@eE%@<=%DA%TlIcy$?0U%9^VG1H_aQo1}&-SXDpoo@LVAdX$!%dT7(E@)?<kMqf9eW7xEthqH-dp)(FxwnC@NYL5aOl<*H}R(0q0ia9*bQ0Gs
1?m6c9B4FMa8ss^3oky)N4$5Y%?7v`t>D>lF&9a@l+a2w}_Os(K>8}4F?~=$_J?{`gSGA3yswQ*0P20U3!h5hAyG(8A;T7Z~pkuY%jSmc=S&1F5f!?X_
kT_F0X>Lp&ysDSQMObH(kxE>E$o6;*)(&S}K^(_a!U@XD_?VWHd$^S}J?&*|k?Hroi`4N{Sw5D>OA*p+PlK*>23g5%gt3<ofs6R(Jg><G0VVYHBn9h7A
SNph4Xz#M|K{5)WMmh>r#A1m)$_XHd@w7n1I&JV>vA_PTDGFFl#Nt01t}b;BCqm?!0VqJogK5AO*4The&Ky%Ugr*GS~Uq9NDFbH_%|(JkZT<NTc_lg6B
@_+5Q0Kp+Z7?DjlZcKw)#maTL8QQm!g5uX~@yAtk&@VKt?$YkvsSW%vs|0N{H#C^@Y&g)qd<Fo}35l%a3hFFW;9LEjN6c0{dLi;i-l3h#$(b>j&(NVa6
ZwaU7z%M9*@hb47YFX1n{T#1DkUD$w$HrI=&-4GP0lF*9g(U<Bdc1C19`rS$Wg=v-GRxleV*FQh+O>$`&bLzD?NQ$Z=A8@ee_LocpxJmN%I@t2=}+@q5
~KCFgXksHBJfv|g;KB#B#X1a<^#&(xHM4hRbRpaev&5%9yRj*b9pRt>x6SsPYU43nS^_7g+hJXju`ZZ5#-S9H!TJBE5PR!CsQF~k}^u{!hMJ!6E0`TNn
ut))FU6?Fe-{oW8S6QeBk5cgnzQT(URn?ziDSlnhXY1j8hzGNkT3&tRA?UfNrW@tg=#DITURf!aouU_mp)qABKqrH(6xePko$f3ytopC>!wrjq!qyP8z
Md!!AR;s0#EqTz?nnEer`_H8e$j`5y|Z@YbcLljaNmO^G`q5da+3k<dv&X)8Qsb&&fbJHcWxjt4Tr+vGQFVK2)3!YRM<)%BIupEy9=GyEDuoZrR2=(Y6
2m+-ALe4drj&|vWhKHc8Du^^Rt<VHksXEQL3_v<Y{R;nTr!nN+s3y7Jy5_R=x5AKr4Mi(1;JK+otRgGyuEV7`UtzH!L8;r%*p|h;1S2MOA2%&}r=AB3J
$A`)?{ZA2$Q6ntDb6EnGe8_d*i31q&^;gHT9_bpLX%!};#Xb{%{uRtusev>7ivRp$pJiUmS{0@3B{D8}Gmsg=5HVEU&VD!C2Lg|BgKt9vcnI%62<T7B;
7v|26-S`Deau`_Ex7kjDMCMf;!1Ek-ud)cpPC8Q*1B@8(LevUVfpGnkXeo_i-SYkiit!nVdQ;#^5_HqFz^llXxrt4iX80LAuIAh$!R5iYVJfKpeAB5<T
VsuqwB<erT*}v#t{1CSKu{}f{#)2GWlSuL=&qt`EbQ^hq5Qu5;Tw_l{vQ(Wxfu7k!m{9Sg)<Eg6)ndIyY`@Gl<X(k%cASU^cNsg4ZEnP?JVl3Fm~hcYf
;30Nm>fj$!d9xY)^a!|cw^rM&Dy?uqH&?Cz3sQX?+Axl%lU=x&2?RjYk4Sj3ISvw52%4E5VvokHbHEM))RWv+iZ?VV<=WP18`*^MZ_l@2e1O%Mz1-PX^
WL9IPgV_Hd?@ia0<R?$grcD9E@s=a}k_$BU6%z@bD6HQn};!90(?LY3p=vA(=u&u*kqy^kRbP-<P)MSOG#aNPb%c0DTXPwIiOw@s7w3`lPkk9N)Q1_zz
YPb=;(|r)cGXrO>O+t(<2DZQ5R**U>%xO-6yQN;&OVJz-sR-K0Ap5M55>DAD(pg06XfKr2^Y@9xg71twbP|`z3h1npZzKk<UW2^-ZHEmk3+L4E8&*8(B
4Fmd_7dhTg-xCl{YEslVo>bvj<5mB48n~vgxb7{TELpGl{%zJ$$<A7wM?G>R|~qsFk9hRCNpt4cU&dRY-7^1su8uxi<=R%c`7-c834VUZZ!Pgbp1h;Z2
y~J!TBTV#SIyl$x5u!GXPiI!nvjEa~URtUU$i@t^**QdQ<Ybdz!K_y}*j4rK5a9J51B%OUvdU4|%|ogU7`AihsaQsQ0tUO8hXGV~-K$V9IbI8_qop=xW
-7&xjHC{AobB=C|EGQ?$PP3jiXS+)dAle{XZ%D=M%IzmZ{JKHG~&?^%K}SbA1&<r&V{)_V}_^8jd0raVv;{SV1`I`BJ{DV~ZdI?ek!g9z*{mMpZ+?4Lz
cwE=x3yrJ9foQb!<GbnpR6_M+KknnxSiBe~OoVkB{p77Z1Opt5~Q6a4gNPg}*^_cO97$vz)C(!+FKDaISpuJ<|tDYg7_fm!}QHf!oZ5>5odpSX}R=W(F
b%M7(>Tse|91`S;jaktz7GJbiy_M*s+<%BA$SCVM$nd=r*c3^pZCSj)`-v9(JwSTRxdhP&$dF-6KzGQnITYA69UO4cKezkLE3Z8pg?E>`e`EqwXC_8{!
n&|hZ~kbY>;Kjgk7Qi-bp82`ZH?xp0M+D4th<5L+eFA#LKGuvEUv^8Cnv&1B9PscxuH}BU-Z)8hOvVp%jdMS6DWz7@pgBzF{jAiEjnj-iWTZ^FF^N+up
O(it`p)HFty@z0*5#fI;XO;*U0Mj)<(7=IdQ4ETOS#3E(r;@S}|aR?eezXT?2q2uL^$lu^t?-0@nu*(CO{rYB?SfQZP$Af<aqG;Jn|^7+;W3l534(f$d
KlPQD2UjYzyETPVn0KvX4cSZ6vtUw6wC5|(4FwQh;v*P-JXrv<wJtJAmCxvt6tr({?o-UjAk<TBJJFXEHpP^ysWEY@?~otu@N{!=-H**(z-4bG)@e=>a
Nil9f&U3@+NO~6Lh
""",
    745: """
XdEdx_UPBu1PTIUJF)$!YvhsN7=fi%%Um%uwe)`lCj#a%>d7)i72`;>>nRAMW97`C7phm#5ftq{!RqMAHmo7E&af_{P0T@)QHVl0VFoZsdu$;+KX^YMT
q{X(E}LafHr1ZnCBRAAYkJ$mSq9;<DHN|4Oh<$bG1t>|0~aoca}DU7PrdcXa%P#AI{F5Y3YEDOA7d%+Vxf5@tQ<q?MiJG@dvevx2@`^KXI(~HA~4wh4s
meciur5NX^&-~ibc0Iv2L(AbdfTVC7<%1=yL4ztcZY{R?uY~r9u4EZ1OH2UK5d#RA_n6%RO$^BLmG&c~zdIdPqZ3whmalN@pAKPbt1U44fD8ZPq6kg?Z
)w;gc&6n(z$RvDHfVFnbWCCMjslC@x-fh2sW;`r?qE(Ugi@TLrV5X&``Lrru|QqbJ5;2^*~AI{%v8N&#T<+rsIg*ECnryLbm4#U}-8YS`cXg6RA7^#<)
kfjs})>)dFFSVvg>PkfZa3P%{**tl1P=kkNL4+=93ifhL;*2sPjk{Yl_tkX;vJLg63#Ruo+!o!ev9=2?QH0->6b~DX0j@Ikh(7wT*xwm~13W5y6SG-ES
PXYTx&7bTRgO|jwMf|Dw*_VI<gi9X%h@qSB>DJHaUuIBMPZSfTANWKI`K`FJP(Gyhsz!QUrlnjcqaeks&F4j`b?|Svx*$*Rb`J;q;x!WT2|YLZ=>6nd?
u@7)20?Rc>;bG$@;7>UX1dV+%AVwOt5oIFfy4^HLObY>1Jk0g-a_uAFdP4Y&WImOFv<G|_3xWO-XFMA(e+aCRCPR~f_O2t!&kSq7`OTkuQM2$FnefD86
A@J3_Cs0Nwc<~h_JYCCh=N9BU^+VSGnwDEH8g$0jqrdsyZpv1cf~rXv;XY9-CQYZm3w`xIRS2-rSo<j;4VW%FKr(k^uXVoQ=+#4L~zceZuu@uVsx<ZF*
A~Amp^E;_V>2^W+DlgV`pUBuq^=sUUel6u7(Y`m-+7jMJS{U9Q=Fna~VBy!(Kd_c3^VoX)rf;tZ!6(q+~LnLfx5aFhTk!HD%6S&pkdd^V%couXk?!yyN
Zov<zFM*|1~a9RoB@t&Ftv^wneL|>$mj9#@SJ<R=;rH3`fG(aklT*oWLn1fVzcP(G>G9dXD>t^zG9fTSv53{Ug<)t>AS-{v}cKHFEjoYpmc2VnD5hymC
U_7!DA#FU5QCpN|+{||#lF#YgAb$RN+tg1J_Q?Z}@_coDvyQV;b2G+f;X$LCM8mQ{+Ze4^Aa&uPpxwSXe6SnXaf$;@?JFBR<1NnZAh_Z7Y2tkDT*o5Tx
n%1rD<QAjC^Y@@(!Dv@NSSFMRf%p7Jl((VBSX{G-_ZrLcCChvs_$tB!kBYuk?QB+=s)a;!wl{+8gS3KUpGkT-nJ{=xoW};IxRYZ=?|+rO~iH?2x0MwoF
>jbXpAY$+n)yX?6o#Dv6tSvzHs{{h9Nq~UEqv|s+KU!wP@O;XC$KfPI?5BYjU+Zl4f&uAAuYd&vpau&<c3hp*p*o>wf9ZZRX$jF|S7~lvCpGNsWsJt?Q
0QsvUz<gQLl*0rsTv#9}O@t2-Hf3D?Deao{J32iKoiRA76wnrocsB2?v?j|5-)GJ?}2X^`m+;edJtg(Wj*z#8)BVoS<y2k7?LS~XsbSqtsmC*O3_4e{&
bJHq{-bdwV?zhJe}@FNVNYRESDixmXvZo|YIwRoDp^$MQU>@kHDe0|)w>$|I2n3o;;R<>2LHjW1bDL`>gnF623o*hg?QCV{vn4{8%s>t&aq9rwG>7m8M
Ip-O|(otbN<7nll3S}%Q^^|-Yzs@9!?IzWDy;Zl!MTpY#gbz-ptAEKxIa;`IwxFB^sw4zwnCb~Hd#M9OK{$2Dk;*M`lh8TG_Arxi&Rx{gRR_Ui9@05Nb
ibav(iwTDL>!B+_JUxq_t-%SiO-<Mq`F_@ewj?<7`(cz)#q%AsG0^Fux_YHON_*v5Ys)Cja~d<`wtj-6G=DLhO5tNgM#z&Ab^XdRjryNj42^!$7Xpge#
z`IG;be16O^e)1Zoqy2nnVVF)dRk;XS!WC%;^aMf7!@uEEw?RB%Bh>@=i~x~L!3c0-y2t}YR{aQ{9SiXmZt4ydB8&~nUzGv5-GU;Y4dzcZT7T1iVL2F+
B@SnSSyEnl&)8aj{fSccxJcEV(R%)3F2PvRI)YF9cq_p=QEbja`J0|g;x^DYT*u8Yv-rA-nP@}OyedO=O8z;czDh{5fG=0A7&wA>kap89yB5=dkOT|3W
)ml{N_5ajN_#Ug-eEJE$7j75=s{r2gWs=@O$!!b^-19d8<@H56zmvq{NG6f<HV(<!7`*8)2HVe#5Rf`K1ggUFWB;i26!CZtX3i?FM)piN9vCJ~GycQF6
S=={{T=UTHpshmt=D4t<NP*lkgD-5$Y1hnIjUHJFa4G7GjJlFyUBI)s4Q)_L59B!|U~7(*S#s5NK>o~OTr4@Oa<^u0isJm{BWEYrr5&gr1#!=O0Nxedj
8)GITV-vxYxZ3?vgCg0-T*Xh8}{Ud^afG2<68mdNq*~ry=o}`oN4B52+R`n@VF8r6H?sq<EOeiugDTXbKb^iveSJF$pgGqDW{}D_0>QcQwGh-Sr8uYwa
ehRz3%+?_?3O(0cl>xPG+uy?(d(e9?&i+H`^`9tbc)oqjdT$M%;@D-8KIiGxqG9))<L6#P$i<Ql!LI2-qLk4hO&UL>C|2;s=e|57{2qH6q*->l)pVoU~
}(5$lWmEep?f9pntb%>)a1|KRNvNF|TAxz|cbFF20dAy>ZbxyhW0q{jJT#z5nli@+SzhHXu0=^CU^_RnuTf*=eh9cHg{;Sw2%aO&B0u8U8}vD@O3k4%n
?kD046zueac(V~zIc7wZnC8tD@lY~OVlUL;~EKHM#l@jiCcpP;m-UAF);JY*hmO>JaNgC$-b-$xQRhJ>O&VI`FY~P$<x?Qoa#AHqTorW}@J&kCT<`(DS
7}X;+U2i5Hq|_?AL(2jKxg_=eq(|6{>hN6tP=I}wG@6mb%-*!?3n6*Eb&O^Q%9&q#rzmCfJpkd9<B8$CD~?{qKo5eS-60@AR&$SKiADIwS9Jw>Mp`lCs
Pt53h<A$^wojnvN?SIsG=Qp6$eurF563xaz&UrB+}EnaG^_z$LbLow2uF^^bW-z?BGtKXNPQ>zV=MsJs1fXM&Zf~p@$|I>+N6zQrnO0Mu@AA$Vm?sPl+
&^TibqLmxbL5?ZfJ<h%=%v458)wCLYo@K#PYsqFqw;lMm+eGBvt-;TM8|=8fvtKEWs4!U74!VGeVm`K>sD258)66t5Vi=bC=PLRcz6_8(bkuen@Uy;_V
v&-FUpn)3Z=0cGqbBlO(FTsyx&A`QRWNH{jX-E!<U{BId0M&klZ!Iwk<zb-IKuZqs`ew*>QpsJ-wXeesSZzIBre<S5}R%<Uh!S$lgIswc$rvc3Dp!}y^
zuWj`a3dtcP6YX_0$f>nfg3Hh~SHt*!GDJHmgs%0g8p%<MT*Hnlb8mJ>xfo5MEa`__gsE&B=@0;|ZY2v-Eps=}7O6a7KXRaNtf3L8c1XFKPFU*Oqp9?!
&3UAgyl3mNz>_$kb#2Q|1Id7UyZcibje+a;3G`Ckd+zHK%&4x(0Mg76?ZVA1=Cb!U=EMJ4E}*GVXf=P(fWm}Jhn~jM<;NK$F?-pwseUX}w9uc_GE3$IY
{B}I7>zaSJBoKyh_fE{!E$c;Z{17lV{?;hhPSy&?!~?A-G8Hi(d1VoU$3{zgo7`*>UHdUOL@HibRrVv>LHf^m8llZPqS=cAIr)lm(JIJ7+$CASaiJjdr
=Gve!`q>p?4M~K8zzhs5+e7dVUGV{~|$bNN{>nylPT=i8GDvz+56hAAB1#`w-aOxj}1g_)2CjvfMx#b`w+&eZfKAd4gP{@eGhl=aIMlROO%nhc3e9zoo
XnG2AO`U$8j`rTj}4v_Z|r`$;OL6$Ho!eK}Al+;&OT1vA^)KAXDc5vXmE>YL3Q+9lwz)UU_6#wMg>(Hjx2Fh>Ru&8`+;Tp#huhi=-ec~_Kr)HIZU9|k5
t*&}!)Nlm4g;1hg|9(Xg?WI>NJQ?z_K>5Q_yH(G?9Hyny08GYk&(r>i}&1Mg%=_Y3)X8eOkq{SWrie{W+E|zY5)s^9(6_-+(?$Yyou=_{yT#SI{6U8*3
CLv;kfRl}cqw1u&9TJqI2&`m{9_hYy%l`~$D>>;3pE3lD(Xc5xEHXnD(>`p}#<83_O}zG#PzT2mH-~q#V{-NL>m2_{uZI2Bnk|d3FJsCzR*Z9E<u8S(e
Xe+9RPyAH4nE;>8F4gPrivt&eQ%YCOj@|<5eK~D6!~c&8>tE)WJ7U>Ou&Iv4Szvgz!?tg%xVhB52@c-jf71Cg_c<#pn_1Y;0t3olSFkOs{0x?Y7l>U08
>J{c_O^mLdv6<hS)|*$d2a6;S?0v^(d>htUS8qVrp$xScN~^Sc1<G5jvvn%$&zIV#ah6Jbo72)WBs(ZQo3f46j94KwH09ZS00jfP-{T>MZ)1f@$tCOjz
Cu;zu3=W_y1}K8#v<_nn(yMuzI!oZJc@O&G)nLgi*{jZO4FQYce3`+zy+az49FoIeil7@EW3tZ|i`7vFrq22WL}>EE~azF-`!X_Sd(46}^AM?hZ68o&X
X`{ynqI)MT_&Qi4lpcODG{H~_%PzlmfIb=JWF3@riK4X5nh}`RaK`h`og`Y6s$c7mR^LAs6YoVU*n#NL@E@0^!6;^1HPDb%hUwB2ztY=qav7$+3YMT<-
(tR~H9<mi?ZIb&qwTCoEY1)C$du)32%^8`ZfMquu`@0}L5BymHalY$<MS2_WOL%%u-F!QK7OR!jxG%$iRhMIPFhH2gXJBSk*U~7n%Kw#IjgZA0+yh-t{
i%chZ!^Z2#EhP?AH!-I)jV}Td!M>^mRto;X3hL=-y|mhM}>fN@%u|~kX(%}WX2|9GVW`l*G>4F_oIvNLpD7L;6*NStJp|E=zgtgdR#pL6Rh&6)M0>GZg
WAKj04l^2}&(N1-}d=YMuP6E;8V`a{<DQ5X4qn5LbSUUUMLHzYlBPe@8krkO_dU&tO`;C;^ha<8&tR^GGc|;PdG4xT#J}%{C!%6AuZ`kkJEEJT5*kj+p
k5L;{56vx?<Au0(se+Zgds{|E~ylV%mOxo$>VR@GhpC!K!AM&!0q>I?RyT}L-g5CCx6_yb8vynX@i?LPj+>tYQqS&l{~{kBjRkQA@p&&FepjV+`S;wt2
{p&(qwO0&h7QZHxg
""",
    757: """
hHNJ@z8w{35`d#MFVu@5>On$LQryj#9noqGfn|L6;7CqWE8k<re)EJ}?l4!i7uQet&`U%f6iyJ#vZ2VCzc^LG9nZFB$?#QcS*-;A{={}~bTf)qGd;nZM
pID14REN?y2bh4#2m)<aa=Y+-*ZmA+s_Lp#qq>@Y1I})UE!dwO8i0{<@KPg`-p^Ad8U_ki?Gd+k~nxTTW2VIoiq$r<{e@tF3@27Jz&o@I*Ku&nvfnva%
_<4E$$=#82fH2Z7IsewR6XvQja;#+KB6XcsBM{eJ;jY&w8!r^Yp3kv%rVJVD?;5knPysY7op|F3Ta32mYIWaJ{IIFZ_vtJm-X5KYKQ%(5rlRkjIFdW(D
GY>JCN$R_L111I`E|@_)ng=<DfVzzbhoPj+^TGN;i%5fh7<M!H-hWNLJGKPl+V?zW>NVcoxjB9qm4w5ye^Q*tZT?(^n*tAV3i+-yLJLw09UOoN;?a`PR
sw-GIKVc%P>y@)$SJE=WF54&2>b-V82%wT!>3ZQ4>F)qOS9+j%R)FpS)JYcCCbLeoTmO60{9sc25heYYYJ~qjfVnoRD*q)wELIaGet^54{40+71oZIN=
B*=^aFw|DM)V&Qi{XF4nNE?UwDxUmhkr6}|T*imJuh<=Yr*?Or^l-q(aWNCft*Lbi9E$t<a>P~9rJMa@l>aj0Pf6XCfNZk7qE~{413L-j<Sq>vojJsw<
_XJ6{Fx@;@0krHaUgiHDG|BKby;@U&05oagK>Sz5eI?*_i~a)O5Im@Cc2ffKNPyJBP9KAuqZ_Nem2PRxC>ENG(QFNRXb6>QOjqIS+c`rRhM*8*wJpKU%
CVMMAVf!)G!Z?qa?V(wuNew0Dkocu0FT&-N0@q@9D6k5Yb1PF{hV6xUO|*>IDb@y2Z}tldZN?cV0NKvS+IHmq!g}GQ@5$uTtX9i6`^P?jXaO2W_lS@s~
G-PuFH01Zh>SW{&BTeGvwPoU{~K9}-x(3ZwX2<_Z-ZB6t7S5`c(b=C~Gcw2Ld+L`Kv+jrsba;(m_tI^uBz$Wq^((ngC^_NPpD+%daP)4L-(p72FoDrF(
X^(@{K)iOXqK~ATN@C%(dM-^@~=rwQTxfZA`hWqF?Pfw!^u(o}h^Q!piXe>#ZY7LCE>;}{v$I_eI6x}1hnKxo<PGL&Mxxp-xZ*F3hKf6VAl}w;^#CUCK
{;4DZY_0``c*D^xale#AJlhKuG?Q3EiK2~95iW2QTrO2O`4BESq##X<3tf!8Z_wlQkfOac@iTDr5e#phCd-yxDj=Q#cB3bpXq!R&Pv##w+cs6^-w!<mS
~ILG#kU~xhCx=FI1+9kGM|bHge8Bc$DtS0OEq-{=s?T`4cIrjioFqw@2iXL4|C@d5J3;mIRy-%39Wx;V>TO_8ir!D%x3aOM^*?<&gcMtnBs(~*S6G(Ml
zeZQ2xotqalQvtJ*4^Gh1CbPnI4{SiEe0(-}pYrI((-<U0v?1wrA4Gg2Q4BtZ=F3FhHJ%rBsizw{5J+p{Wm{76yx0zhP-cEH7-Q;%&49s9s)bTl;qCZ}
a(`fXz(N7dNeLSj`TlSs5#foX9Bt%s(`!(`N0%azsNy%9|YgmENA**WRQ%AY2d4tLdCHNnCYi{AP?Mx|;=mac0+91rzV{}n8t4oKxLMxk`~FfWCm!?Z#
ctZfTllV0BN4818}&c2PJOZCuj%ytXdZv({<_I?a0KZd!yA3W)93yqbpkdjR{elS1=(=+MAq5Nks(#`$tswlFxPA(k0ogU-VE(JmE>2q~w#loZaFeH3<
CobjzWnwCmYw2H0{Fm~V^9>CmGlltpxBJ0A2LTK%HW3Efr!m+AGB0dM%vSERf&CL~UKtU~3P}MNn@zqd*1hfQpZ5*jLB>C)DL6zyks&_wiKcD>Yc0pta
CSF1{z6a_xSV?(_X*<UED3a+X%!k<EN^vmUyXcjCf`T{?7gVD0Rl}p;U%(Sa|Z`8WfnHt1I8QCkwAZ0O0AlW?R@W58n|g|!H~Bh#XEe6Tal~cOl$XDKe
=Gff{ajyEMCcM$CjU$aUa=Q$`Y4jA=(lxzTf5J`esFb?aA1=VGl8EXmE%w`M{_fBwZuW0Onr*dUT6N3%VW=6v0FGW^Lj(7^x`%#!#^+qtugc@`ee$4L`
;weO(}&5mnV4k*$ve6?umf=;D))Rfa9F7Bf!GXEoKb9s7a%pwWsh1F}0i1zF!QYAMHZxx|HZBRv<ULoMa{TiZcM1*QXW;z864JinclehcUOp#ExImgQ2
Yuw6Nz<1{{qgi#iOEgNfeN?~U2>jyHMY0IgZ%y8ABO30IK?H-o>SE;Y*bFCbxaezM|1a0Qm45FcDHBwU}_4xG@u{Yn08dDEXkFb$siZvq3y=cvJACUbG
B>}TAT6;rlPT;zq@f0W&HRSnVi`q)c``)mO`<`PqKplvC3+kZ-*|SruU=*n}k?$nRQ<dE5)XWfyc{tKffg)r8HIq?_gc-BX5w>cmyBfBsCJiQtmRJNAi
;2q&5q~0+MR5&#X38CuBLB=tyFx0bbo&GjJ3NwakDRTo>`yRy;zWMHH7CH@?Jtq&dciLC9QUc-(Xw#%IL`?|&EmA(Ly}M2|1=7w(y><YnyGqh9Op0I)L
>U%lR!MY31NxguMRc5UT@i#jEw6My)8$|;EmFxp-JO*fG4Bg>9f2Wy4Z+*`Y08edJ+SlbZ520C+y;^rqsoqKd^OP11f7J^aWyv2WtoHiZ=Y!{ZhPV%-G
9*pD1;{x~kW>QjsB?y{=Zm4sS@?7v3zjT1WQOT0rJF=i_dT5*r3#jg$iL9gqkX&xafGFN@}PjEd%kH-3FB7DtExG%xaC(Tx@vwS6VucQBeXsV0s+PMi5
PofYU(K6VwiD!eolmSi9@h6I9O#!pr5Q?+NH6kTGP9=)FOUE+8-Jq{;Rb~Pl9LUE%lrq_?tqTdHI{Fk<*?nlN4%yuU@Z>>*9z5vt5*r6*CDiVufDb=Es
<1^BMUV^Dq{DfBr6LW{q#Z6sq*2Az2E<e6CRq<DIm`cuKM=-kr*3Ihs&9ks{^XVc+{FtPQ=xJaVUQU?2)0zILwSB0GMNDf{@OX1!ww;j%`E%>KdnH26?
RTOJ>Or2!aC&Ukm_F;XjNWn<TDBHxXr!@GwjrTL=vEkfc-?X_A<#6caVG8qQZFbTWtzUD)V*II*4_c{ox&eskG2+iU1P0->{x)yNnyowIk#6T*5;C&$c
$ph;0E8DqrQ77RbUXxkV!bxD~_DJcx_J2is^)FeXB6URW)k5#g+-;`hF)kXeP}(kG9Tv#gOYd%4i4uy^xWFBoRuBQ0c~W;1HB!m9&FAR*xKUpWrbs2}Q
$^lK@b6l<MS$!<x7X=KsK=F6x`?F}4lhg=p4ugaZhcs$V5U`VE|{Wr{Z^UrYWg2PaKJZE~f`7B!6?0w;0~ahfN@W|a5yvFVANG<$*nZ<U2w0B15+so!%
4!*g>JQ*UOt(8`E?L#fjQKwEH3d>8Ao=WShY!P`nBcxN*;9>P3jz2dY2>bK3rg0vbZPuNLSy^vjpd9M(G(NKypz}E|p&uq4%U2=*p<Rc5AdJs(TCCf7_
k>_n=n2Ongq=DUE9iS+I{_w*?BzPt7P)H8H^TpPwU(F)}yU>0KR(6`l-^Sb?aOAkq$fGkNwW^IjUn%UHJ*MR5+jqv4CN&jhZ7Zb8G*JnNF|8to1CtIBa
dzdsCk@F^|9g`k*8lpMG^fvP8Uli^7xBV}BDKR6OZ$AnBX{?dcrpXkw@e^>1gWc!jIvp{PFT$%;g46-VtNGJH&mL#x%oHnWW-;N#;1H)UHaeaLE>=CYl
z_&3o0wIF@XSknm~I88A-dzEnL2}vYXwg$WuufE|m<8pd0gvUA*;>7FpI)a^p(f4~`P!1y#DO{Zr=(Y;}R^XtcS~E=uqAT<kvTqCn&(=a2KMpPnO-)ZA
nfR;d45*$ZV!FIjH73PJ3y1IXxmcdj_JfZmp8b4#xEomf_%M$P}M<h&lVS3k7Rwm!K#!cv%j_*k%&je|RIKY4#7=E7Q@4~c@VNH&phy$6eg=I0@?z8en
MLgXt2(Ri1#JPK2uAph7q<HhscQQpJ#j~=(z$hE{aA63ZPhy4}eEv9x7;jWrPt0*4O!T<?D%Ov-$?B&H(CV3UC5E>cAXyP@3PWo;rkmIobXkq%+ak(~y
9a;vUO0gvWZWD0Sc?*Oze+|1`vxcQ;cry-#AI3|n7>I$REYHA=*hvdN&cV_<E3-iA6P9|)EP47dL~DRT!eG&*ojwcO--|Ua{p<l{rcRXflHtH68dFpdR
5Ml`ISg<<mE9N8M;w-LUE1?5v|6Vwv|zZ_s!9a6`li9N$cUOT@%PIsNrER~J3KTsLskqHZN9ejSFn*T@_KS_p9U5XDF4h+Es#?XmU2DLLqQ#izJ~E?$<
*js3rd&A(!4j-#?N&kZ{YDk<(6m($afU-+*neI9!?I1dK0Oy%W5HQn{mOtJuGcUT0au1DO=Z3b5AGUC3!k6ixyhsxAcl2*u+E<d+J#tB@1KMUML5hB$8
{#!J6~xj^!ttCJ0o^wqR*rt?3m~fKtS<l_^ekya6Gmc91+nM_VPQ`mxGmcx|2vu1@CY`L&X_Utr@pzjG+3-^m}}l?R9M&h<NN-7k>&vEBy+KA+~Obl9j
kaH<^--B7x15Tl;k)0XQ&bO&BJaJQU*ZNb)to78BR`*yk+NOdy0mFEf6LZra1PvJ3dJJ^H192t}{i`tGF4EshK7Nd6xK}zX7$)Teen@ffVIQAl)m!ghI
pUQ$4h)#38m+1p_#&he10;arwMX%Ls5Q#M+#GfdbSw7>)U+8{+d1SKnS?C{kf{6*wyPJle$Y+?yL|losE_O~B6FI#4Id*4Tp{36D%&e=dB%s{b78OV<%
Zgha+qnukH@hpTVgg!f(*a@I#1GISt80R0k^S*Mvwuwf(6m`3U`UsB>zm`t<R;^!sM00_>!oH2PnB*Sz1T2lofaQaZyox7&SAqvAvy^@`l`hyp4by?fB
1o#kf>Nvdb?lBkf1^{NRL-!8=Ru)1>YuOeQEXfTpulTqf=r;Hx&}kKu?@=&t1P~8`Pkof7euzQvsRyepo;DqnS^XE{v{#=tTYA3|`sE*j@|9OhnGPU?a
c_qpT(j96ctR*vJsG?pZ_v{qoAdChYIhf-e{p4$;2abi6Z)2jmkkg~C%NE;_$Kj7bSQ*g_~&%Ac_m4FdruC3$TVIx1t>uQ|Dl@#O4L82u`dw%NP+pzwc
&a$tX)oksWd`vC+j
""",
    797: """
@M^}(sG~MLHz^*AY7x!vCJvv5Z6PQ*K`MUBFo8fx{SaCaL6gQrcRKnBkE8@sBk|uZWzKSl3nJzf@q}S<#?&q&2J{761^Fv7!hJY^A5P;D=$93nt12RXH
qwY}*(`Cr9Y_%3uQe2>@s}uX_J5vUMD0#<H;RrI8{S0Z9+Fs^WWx*7X?_gQrO-#m<wNI8{$6@%M{?oyNIAko@lya-lEzdQk(=GXjz5n(qF(uWuM`>d{R
tv$5v-zeufyhc;Ekseyd{&z>_0cC>4O>OC{uUJI_`nMUOW(qd%GPV;YNjeQPH~lG>i2eoSbm#*wP>>X84nBlgT#NT7_Uv(#nyxb>v^ib`O(np}xW$(N*
D{Ycy&bsr|P3ol=kMI$6-^J|jKnw}y*BaF-#7J8x#{UQIzjh+Ki<WH-A*aj~>f1F|BWxJSCcuFP10%fi=6Fjwzjv|GX!G-^9{4T6mIE;T_16vf!y6zM9
@NQtI+2M`Ej)MiZ#B*FP15810I9{Sch68fAa(f8GqQ3<sWmD=t~O~pk0<`qD#Mu#)$;8Ik1+csu70$Wqhtg5sVCEXE;Sq5ZLAq8D-i1*Zz;<7Q7d9RT-
rPZQv*dMJA0+-T#4Cnnz-^=EK7!5C1WP_`D>{RC+*zvSWi(Ll{z}G2>Qs8x7D~Zu7Urcf7?VY$7KBqoc9BkScLTguY(TUy7WBw6(X!whhLRffC>*;Qgc
CPF@;51!Y6#Qfd$Ux6<LHx3M48|kB57XjmenMfWS=U@XpC&GSxg;FD-k7)S4-Rr^-60?B&&TF9Iw34FsG{=~fH6Q&(m&AN`pE&+p(H=h%OPI~fQA37kz
WgpB_2{X0|8TseY)w8@+z9My$37>m<%}jQ9=;j;jKT`mTKxX0Tg_53+`Gg?OJc=fEio#21gBr^osnMXFFzlZ5D#qh>BzO9qA|&ccbEF-DD{chk54zrDV
({3>S*1r|rV&kML3SxxGstyaN4YF>?|2xNDiJ1Zr6On|SWezYL2BdE8Iica0#hH!qOW*BgCpXA<KHy23b_6J^?=N}t33|4y*)Ujot#MNVV0o*tQMnCVh
I8URafeVT9??7J=z;o4MT3dpCn=r*}8{2MQ6`_ydI5)0IES!!n0@z@n4Mr#pgqB8Sv44hVpn5A-;l)v}T*1!df)Z1ryOaaADo3`5!+%Isp`<=#6+>=bb
7c9vNG`ZJGQ{}$FhB>&96R}ccw1S|9Vhw#*4$OHsxAYo1(0xxL<4#|9&ADOQxA!t3P`)h~;Is17(FJ<_6WbP#B33%O40`QT8PBK$3RQL9xIoV@+wuK4j
VnCn?gDRK&1FPssFXO<+F=U_xT;d3`NwD2LbhKUg=vQ!m!PA9t<sjcbx(Q&w?J?b*y?f~0G^Q9I2OY!-?JTy^Nvlvu=rwvepfQ`uGAGX&jee+)EQn4dO
a$bKiIpHzIB9%fhkXS;-k&w@#Wj5UaB!k7ni9)qTjA9*+^%Oz=YB$yz2aFu@VHTIJ@M;v-(q%`XEmW7hP~q<h6|5(ZCW^Z=~#C$}RNPw0qRt?qy7=iCh
76HCDiUx*Z5(BqlX|fS?~9oTRO`9Vi{+#WtU{^Swt7%f8TOQ9ZfC$GNYCk^Yc${mQ?{Hf9G|2xq?>HR4>W&|EQEnJwqa4zz`N4>JHQ&y^Xah=%HvgUe6
naB6(+{|nzYo^{7#uvME93_2_FS&(h}cETg1t1=A_|6ENt?`toZWo<qiZD)cm8Cu#HQXKj9c>7QcDszT}K=G~~6K-O@8>MP6Y6X!UJ#URqkA|Ook8we(
EGKL9jVu#ah^n)ty-Fs3NI#cZ&cFaRAc!R}qp=k8LG!UZoRm<lXqilJwoRV6OhL2NCJKjNGGFBmxbiSXC5q~_pDB*V`_rtncRW{`Ny2;w%WE9mrDMK-M
p^rp;(^WmHH@=KQg@4Q|3Wbk3Wyb13Ym<N$5^|w%pfxi9<-LVc(0EoVvY@t3i6f$#%vIpBOQu9Gmg`jlvwl!LYbvwmUDC+wOpr><gT8fKvc9J{yFO5GV
;)3B2&<%m~G?L=c{bCqX2KY?XIbO*lku*y7)Mo*d2Y^=z9IiY8`dsGL%+kF;*g@ffhc;Qx5I@|CtmRTOilyEuz0VU(Y>C<-K{;TgG?78vVZi2{LbHFRo
Mdn$)n=l7<o*GDMvw<~2e7j%RC`2#U7tO1Mo#z3OrqBytF&U}Tg(hKJLz{(#Bbmws8kIs?u}u##t9#qvBn(P#<RG;~guDi;dzBh0NM0%RT+<_3avDA0w
SSKf|o$uE(59ffjR&(-<hhoHoh>^EOZm3OmnY>EYFIVtE*7*KAR#rA{<!xc4hJ@Ydf1wuq5cal+jV5^V=>PAm1%Hn7_s-d405^X|}C>&q~V=Xw2^CSbU
a#WgckSVZxG$F=aX~FZsvs_$OVyTPf>WE+x=pKhOc0@4h!*p2dxI$|C|C2ynu&H}lPDCpInZlEpgU=OGg7exAUfr6n1S4>;JozFZN<?vtA#yKA!>A=3J
h+j3zfIVnWgoSB2adDA^rhdy7k!5oEz6xl4$sel+JWTojg^lhwWM_eI>G4D7x7qlb+DtzuX4{)apCDnXv#*>Q1aC;)Q4<nkI?y<Zc@IlD26jvmaH`@dK
NyIt^aJ7sYe3Sg(Foi7{b`cmQp2&Wp=vnc587S9B)Z7fz=lNSoU`o2dZJ;-=>h<<(7d}f*e`Kk2)Js@=uqAacl?E8t2sAL>1{}nxW)xJXVF5;EnPLHIY
Hb&92{)QI>th$D#oF0(*}axj_h3s(v(ob*&1E$1BBt_x8?HfPbSwu%;-c<%_X<167l!ST6<2ayyF3eBJ35v_0qk4d<Y#HOVc9qNRd(k-~X1h*D(`en8^
GlpDSu#{5Z{n9QdzF-o%QKzmj>!_?dr1s*Eau>s)!cb(qZ@3>fj7)RH#pD-RzbK*dz&m#7=q<!j7yrkpODbq*Ky?+M4K1005{M`<sYBM$W*hSJF^YQoL
)_2!)Rv-_Mbje4L{Er>v;t*bWQ4sU=36|Y7oNE=%lcB~bixqjTQ7eS$*i*EJ3_Mv9RYW5g3Q7ec?xs>1ZDx)2B%=gwvv%wc4A$$H_x!fxxjxJOE!P-FZ
q-`3dqY)Ae{!55n50Tnbvr@so9x~(#0K|AJk!&|^S6<6^Fi`gAm$>!=S;tl=>lTMppvm0NtSQ$UDJhEYsRu(y$F0nvn@C>PBO#%<F1~?yX@U#9C(~R-M
ObdUX=OuxGNQ9(?lrNyf?Wj^EXdo$BgE{3NHSu3iZSd@wHr(%l(A9*Ywvg?p{S6umI_x9?1`xf9C}r-!jb5WL=k4t3OJjC);Yhgw4JZm?Pw81QsJ3Obn
BsfOzveMnwy0Ra9FNg}nHww{x$D?7RkO6(U#J!7TDF&>J_&E>DL<VP21FF1|guODv)?O6YGxahG4j*4rEUOS$E^*X_FSYyLsz1{b{_&}b5qaofE!S>vi
tl9||?jS^ip8!C&8;_mE>&$Bvkr)G0+K73Q(AE)YsaJ+^@P<cuhqE%3@llOV2z)lYlb7T>zGWKy~aM?|9XTn;IudYy)1tN_N81{6ru_f>vWhQmT8Aco-
p1qr6;EKm(bASZM@!ZzYQRiG*j_^XKAS5&H7yLQ+x6ozVCbf;HICI9lIK$+Ge9@(Vt3ASRf&1nT6=DsCl<VX5B0{ikN0T7zMP}^%!1VBKS`fa&{M>ZzB
Q=0j|JHsskv4=*^d@f`H<Z_AyeX-xE(UZHQHL1Zm#+=>QXlfk!;V45emD*f^Cr$$3ya$j!a=aQnKdskaDQn>)UrCD(NET<aql(m7xrq81AMkE>pa10ls
P}cu?6L;nDPE4Hw6`pR1n0R*iXF!f){o<t*xj}<c(m)g$!+oE-s@?de-tvk5HOm&nLP@J}z$sh0wuB8x{I$l+=jd=yQ!ydCg@IUk0D5bo{^o`YhsIn?%
&9r*DhZo=hOAs^jPbTR!NDSPkeI7!YBVb%s(sniyjG%WSeUlbrxvr@u@IU7fZHK!_bpnJbIFyV-PncuXOal6q7aaT|W3=>S~|5DIKTasZaE;3AK82(rq
FAeegEKf||5+sQ&hQ?ulVeuoRbV;v3~@Lqer&ulm%cDH!$`^TgnZ;@|B?48yF`+9pF&TRPW0<|m6z-#6N0A5$7MW4O`s~AILvUSZDxd_(g$8Lt;7Eb7)
d8sV~m5|2sKi=%NKOlVd{x)ZLo{Kad5Lh?CNPq1kUQyWGv<UcC2SkC|DRAg*&Ry*i5XrM90FP&hKj@V#2tSUk6|DtEj-&N{i%7cFz}5uraD3@;GEDkQo
3qwf@Plq9#j)kM*qh3;gky)jUl=4|-F|49DKdPD;U$dnkb1*PBzMI8HJi)qL;;=7glAy5wkxKUi_T)6)do!+mEhZUUdLU-+0{U-y&e+UY*Isrc`_vKks
70}%*;NP(|?Lb<=i&&(ghW^`LfTU(uydSdU8J^Zs#Fvq;#0C*_6@E@7Z~|$F%^~{TM8y0eL)4oE2H&d-%l#Q$2H9Lixh0yD?Z5zD)^!V~5u-8aV)KJ9u
VB^npo1ycQRQ7aLU{!Q&@|tWS^m*a)1y3JVga1*7#r5BmbshGi=H)ACat#5vP-*``@hI_84ew5R}j;sR&-DM^bVY`0-W@~*se;hWR%i&$WVmc)tx`jA>
-DnDPE;bw?AGhq197j<tncS3!SOK!!nBQx0?hWm3OBJ!#;!f@NI?G69Mtlpeu7{I1tsT*bk&pbm(w(7C8mt*qW@=bZQ%S}S05J&IT-6xmr`gqHsPLrk|
p1wojInfEUsK&S;0ZUxp>Bp0O><Mce8XnK6?3S&@ZVHr-ct~P3flBP-4#q&b*s;)@;YOnmSlQozz)+SPKXJNuzDT`5*$hdtV+X`#_crF>pCQFpxy|e-w
-pH@l!75(C0M-lL;=TOY`NJ{d4raS7>0qyVx)}WRF>?6uD<e-K1)>bP3Pyv;`W9P)_~kU$>z;x-@znM9+c#7c28E*BNZTQ#9Q@Uw3!etLIU-7BC_Ii1*
-@6$HXOVkrG?8?5Su?b7A?-fhIs@SYE;d@wIy-WT_xLaR&FA1gG3ARPQ7gPd6xFt`o|I{c*|RyDw@vUcp(1=AY%DC6^?&du>GY=xFgQ-#gGtP>a!3jA`
z_{!EWd2Pr$jOtuTaAQPJZ%ENOWT=jR%G@Ax(edp26Ic0<@9X#=b4OVv%>!6K?#|bIp4B|xl@@_{!P(xNsSBcfdm9J(Uv;7l@zbLLtLmOhyi-gv2@W#a
!MKtpyq>a|&L-x^w
""",
    813: """
RZllu?et_6$)I~?c}mX0>cVhAot+%U;N@PDkayMYDW232J?VCjy@N%K8c3p%4<0$OujHi`$sZ#_f%-)t`EpaKX;c(i94$=xPV!k{ppIi}j8J6`Nz?KiH
G-oW&C%*WA%46TO){9|fP!Vmh9qz$ul2g9DCf8B;+mPKLjgkSwckv+&DVP==rb_ao(4Mh3_250Kwht(D)U$OalD#Z(7o`m%SyKX?r>SB=V~ef4v6;G9+
!!$8$3y(2Gs8f3_oh9w|@e5Y?^|g49%nu_@F8DaVzLc?lR<Ig4&<F<Re@7B@g(B5pQZehbemcda0F&`zo`BVM(oht{*x>HSia5h9_OCC76?eq;1LIv?%
hawxz1FGpYLz$)_ztZK~()d#(6&b+WUNf4LRmvP0+yF~C_H9q)KEXK9OKiz=!ix`tuS@DZsxh3GqeQwRmQ0eTlH=h*1)Ct|i$9iphQvnYzr6NK{AjT!|
;zc|wJ0^ra&<B<R1rWG64TwcWlSQ}JtDqi#qDFEcpxcn{sBv$Sdjj-q-0LQSFC?jBBDixvR);CXMm-8U?I7ra{ygjnW+^F@GcbB2$iSN2&cIHSwU&))I
UqAIaTOk*7lO`eBxIIl7-c5QcUYTt3CqPc<;JHh|45t+hK?AE(GL1an*CfD}TP?Jae&?!Bid%95%bb{A+5_KSE2=@8H!2bzyBs@49TpC>!s|<n99<Y%M
2fBL9QiHrCxj8q!P0F?hr?Z2K-Krm)fJW{wyVu~X|4jft<Q3gY4A1q9873+Ks5s!*%f`+!&?$ktrP8iv9_g8s*PYxp%gdPz;Lbpd|BNCH5zxR?r_H-?Q
@A02`FNWf9V5$LB}@c@z*!_eHm~!MiDUFk`%3nIo$dY<Be22S<~v{G8~*epVVkm^<PcomcG8B;}0mbh|Zgd*1HfB<4FX=m7JJ;3^w&`Rnem!Zp!!v9Gy
XR=evTnZJ;a-WCPFzsH)S53!Q;K(jOg}|H=F|o7Z1FcN}#9@7-0Y`#nu%9?FpAryjRp{sxVbzKPk+<$`u_%bVyHf=fntGg<lDm8*)bBEZ4E*L*v|gEc!
Nepd?p1F)B@D*<!fr(tVnfvzZT=k>7hUOuZ%6`i+Ca#<;@nhb^q*THmyk|$BH+x==XP)k^8$hkfCxlvQuHropKkaUB;5D}Umlhb5d-*Hu2F9Kupo>q?g
2=J0uVey4Xpdi-RM8Piz^jiAP>;Xk=XNfB~$>hL(K-d(t@z?~-4wGElW*`TI{3ql#jEp07a2tigY6+G>CWx&>&4Q2Gm?0D=wm9H9<98vh`~O3_pTTA<0
Lfne*bJ<2^TuDxy)LiR--pAp9Uzm>@^AIvr{nbHZ+7j}p_ofr4zP%DcYB&uSjC9KDS$)P&?epDO!??&xNXa)FOJ~4yIkl&OF^3oNE>$9^#(W?HnC{h=p
MT2YRz3t&pt*<V7$*bhK9LtJ2kB8;jTfl(=ybIcPx@b8y2={>@EpWXsDZ-!#?-M&ofP5nh*`>^K0!}&5uH#=WH0MyF(-*KB`pUEXn0-EtAsrNj$VRb#M
MjY4p@y#_By@5T~_)<nTzQJ9uH#4Wlvy#%vba7HTocIzGdFxR`Mw=N6WhJTL1MXsWfd;^k384rEf_rB84EpI|>L8GBe%kW>qZNaBTfvTv@%)w6dPNG*7
l>8Tu_-p3rdQbc?;s^KHAAE@w5+hHaqw;`mH>C*4#Mn#z>QQ?tuB%hQVxTX&(^25$98nJ$r1`ZH!;|taFO_2D^68R=NwybGEqf*=6)Ls@o%l(z-<VWPQ
JIL}*SayH!1Mk#8!(p6@$de(^xd9TVEDv|p84g$ax#W7Xa3}cB>+0dG7{sww^e?E$*2$22R9>MclC5{#p>f2MwC|(2V*Bk=RQOr@&V^CHs+YC!mXH){8
4gc?rIlhDi{FhoQipimi2A(Q!s)~+FWTP~7Z9^cQmEB4%VT=s+`i48q@PD~)<flO0W9I2xAgIWM0OIk;5>#q6y=(quG?klJ^{T30T_xs`eISpIeHzY1#
Nl`wMt8=#pfs)A*;twu|7!vKF8XosHUge&uvC}j=CK8x~2mC$cnJU6vX0(!)*wmk-gZASE*Puy744gv&w^~9>#NrPCrv8kL%UfFy=So!j!@x{B<;T_JE
=X2r{myt3`NV#(2tpw>2?3)$QbI1*WG|pV)1&Y|$RPAPgr$Vy83ogkiqIoi-?MX6t#u_ibh&$OYdUPHI0woaJiU^&+(mXTvNYlZs2X$uFIIZ<VPim+#H
;z!_ClUmH7FtHj-+BDMuhK5@rFtexy`tdI3zkWvJqF5<uOfX1k2ktty`+EsETz(HTWRx1OYNy5?Osg&e1Hw(eO#Nco0Hi}Kch?OCaj8DEa5%JSAZG#Ws
>kI=#Kf<;s5T<5i_`O7Ztw+{Fp1cs()?jC7U0@mMLjT9QmXKT3W~Xn?`{1-Rl#Kqb+H+6<l$AY5hWYaNp_+9Mx_D(SM4M~OIvVjTMq@_+GWr)obR0l0K
`7^(JnNFE?^W@mrj$0~!7sy(vP+$wt8}Bxd080w<YHwthWpe*!z!A4W7+t!RqQl~GV6TD1KrEz16%(tamxn_x~M?M3nH?^h}39#HnqA`(Ho{`zg{`QdO
PP)N#pXm%vhr}q>bzFoM8#81gPUZ$RYcgHE57*PMJEBJt!rY(B+R69VcA7?5Qe@EzrwP5?k}cJkD`wGBQ~1GGVXc|HeS10L>^Pp2WIE6;!+PsU5aV6}p
6xBHAM}*x(UV)Cu(5uaWh6DwSi6*(^o<ZL32oz@EIzrVp70ItwXoE~>_yInbRz@|VrV*uJ3aBmJ&xf0u<^BxHKY-lW+46gfaNS8?HPy*xZPyf=en#B{S
O+IpE7Pd0+HHl%}sbaKrXKj@6_m=2_mWOE;jvNtXXKv#sRL6U33Uv97-4sd6&Vt}nt$ixJol}s)b)3~z&r$=V@P2~l3q;tm?x5Mf>5Ax*|ZM3!ZiO$Hw
4&mrdPK_LTSHSWxe>4+?K?8ZzOf{=6wu+1VyNK(ep?KfSUj9*K1C^=uTIK946K}Y$dkY$_cCwh;0b~d@nyyvI>=f3MGA&QtHhnXCp>5_Gn6reV^gc!Kg
&q@4UPAyVXE|3em4567P>hS_5}`oWn#JnVPTjrCD93vnP~wiB<_oH`V4B2BFq0J>62YEYJHl8Qc5aFo41~mPnefeX;c47V088jvRaz34Mak$7U$Pz6Fh
_=8T~Ud*5#e1qFv*g^p<DQEvOAI0<iQgE-DHbJqdAvHA6F_cky+ouZWAD#LuDwSezrE>^V8i+`V1QdB}d!+|2l)dMeLekzLWQ9wIuq5CRg+XohZ~M9g8
?N2B7De5JP@-6#*sk{cRn2!RsXDTU;B=Moi9oS`il@UVO^S2KxiwbO4-sUC7H0z;OzqkB`G?3icZfR#*i7kW4AOVa#G<pUe2F052_201=ApaS*<{{iy*
@OZS?ZipaR9>9Se{7Kl9Yrx0uO_A8{3>vsSKWf=rY_<8y&sC4K<1V$JJGoJvA6tuW$3^FiBYkZ(Rn~KXBrBRJA(`Ya}Z$}bLPT7F{Il}@Au`G5ej^w1l
;W5a!xXNXqo#IV4@HM1KX^Vvx6CIt#6`hN22`+pZI~9*@OF#$+LwN*oJn)p`HG&hD$gh<{lB&gs!KN0&5Vh&jE0;|GzBdz4f`m^_iH5E|#}0F^*H28vL
N<IDC8A@3&SUE}<{@oz;?ShU{Y5|uZFKD?PAvVJ9U;H|7%DT4<vv=`CTi(9UZoO`2m)@CE!ZxsN0|XPjcojPDDKF+g9DPu2cPVx+7r~b%>8?1Tn`W`d&
-C2p-8)kreNSnYcj+hG+wM|Y2do9?9$0PK*!gO5Qm0HQyE}(xIs|8$}UkBrZ1yV8f;4bLZb}x1K#6__HgbZC}m^HU?WqR;yxxp)XP&p1DlFG$M0$3PN?
U8S)IQ>xX6SCFH&%dZCZH=sD;*Clsjl71;a62Pd&b$ebheENwT2j(xcV)PS}1j)-73cFjF1-fO@v8Qa@963^**7GguOavj#D50wanM&pELztYQbzb#4(
Q)zBnw10OPmG;WLk$_5^x<M=!fr`MwRrXHZHyEjG(>;4x?eJ3;q?%E#<AtE(zaReySLEO55Z(<9k<5r&~DBztu)Vk3GP`Y{$u`v^D`AG!c1jODla7x}Y
!pEn1dWyl@-2xb&_=9$IcKfaFk*d((l6e>wVPWg{RYP=*K!=5t1NF~lKYwnDYmC>)<9D3xEYh4)@<>y0Xtve2WTZdqTS7GPgQ9>7ADVw!1)2%<f~ug?1
~ajOxhQ<|9Ucm101v<jYtMqZWVqNr;<<hJjk@KghrZ>7kp6Q-q5jckhf;Dv5y<7ICfI467D*2SJ=g<Pw2LT|=3;Fe73U94yi9;H>8e4&Lv+Ao8<5!Kn(
6j-s>SP2Z<81I9Lx3Wpqgco<(6?2n}KW~b+c`StQ?FbUI>nNdVqS?V>ut)tMCqPj>Jhh=nExaUOOdEf{A<L^#`Q@>SMQ(#Q$z26%@2+Xy#CYq=~W63~j
~ts4uLOL6b!~cnqO2^6jxUPEG4j$J&$F8feDRj+iDA6)arn_0T)2CyT5$3nW4FN%cG!oJ1$|{AVYz2tYP5AqmIdgQbk{2me_hX7bg-1bx9(riRjaI}AV
6-rIi|%<3}lmWVkVNApEGsLKKZWpF$(;D-mR(FgTso3N2%U58&YempX-VH?Jyl_jfZb4mZsD9Mn@wMSy+7IM3&hb(jrIg=nsrgPx|8VvNqSBuM!56M&G
VZK|K;_qd=Ek($$-Xj6Jy+oEHR3eT=YdLK)AFE_hBJz^+-yA)?S9zJx5!&^|ysH6454VW)SfF#3VPZ?i<I43bdU4W=OD=QnNkO-4j+qf8To{nF8(R#Jx
iR)H=7DJ$jEO_$%-#6Z;)fqE&=0uB!)!SxjPhe2V`x3YZtAI9;l9lq{!+m86|gEIPZfVai9*)Z6n@dWZC@)ne-9pQs{3!i{wW{kwno-^_ReQ~wDLLe*(
+Ud7>!q=9XDR3`r^QNK~l5O!0NrM$rKh%$$YQG;jrKB=`75ahItwKbNMg!bn$usN-%{kQ<>&u^#c*zxD=B`ut$2h+8p>Zn8k0X$@t{?P?~x8UB=rWahI
9^TSDIrIE4QKl*7(eph4!oiQHS6&~{K_^T&_IoN;9x<$n1ZKpfCUK662cR?&AE+O!vWKG`93=eHX~%;h8}uW=>SX=V$HQ`MZ1J;RJd+How)j9+ke{<XW
#S&0M-Ec)`#nY!(c
""",
}
