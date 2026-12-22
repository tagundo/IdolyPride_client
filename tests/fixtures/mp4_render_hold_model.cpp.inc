// Shipping render-hold blocks over modeled engine/query leaves. The including
// harness supplies the C++ ABI types, game_call, mp4_camera_host, the owned
// draw ticket and mp4_gpu_ticket, then fills hold_model before hold_install.
// GCC flags the shipped one-line `if(a)b;c;` style; the clang device builds,
// also -Wall -Wextra -Werror, do not. Only the shipping blocks are exempt.
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wmisleading-indentation"
// SHIPPING_HOLD_CORE
#pragma GCC diagnostic pop
namespace hold_model{
uint64_t source=0,job=0,tick=0;bool prewarm=false;void*camera=nullptr,*context=nullptr;
void*player=reinterpret_cast<void*>(0x100),*presenter=reinterpret_cast<void*>(0x101);
constexpr uint64_t logical_frame=13,physical_frame=14;int draw_receipts=0;
struct Source{void*player,*presenter,*camera;};
struct Ledger{bool pending=false;bool pending_auxiliary(uint64_t j,uint64_t s)const{return pending&&j==job&&s==1;}};
struct Gpu{bool configured=false,draw=false;uint64_t source=0,epoch=0,active_token=0,auxiliary_recipe=0,sequence=0;Ledger ledger{};};
struct Receipt{uintptr_t rva;void*stub,*trampoline;void**original_location;void*replacement;};
bool graphics_closed(uint64_t s,uint64_t j){assert(s==source&&j==job);return true;}
}
namespace mp4game{struct Binding{uint64_t rva=0;uint8_t prefix[16]{};};}
namespace pin{struct Entry{uint64_t rva;uint8_t bytes[16];};const Entry mp4_render_stack{1,{}},mp4_render_camera{2,{}},mp4_camera_manual_render{3,{}};}
bool mp4_hook_was_statically_verified(const mp4game::Binding&b){return b.rva>=1&&b.rva<=3;}
hold_model::Receipt mp4_managed_hook_receipts[3];std::atomic<size_t>mp4_managed_hook_count{0};constexpr size_t mp4_managed_hook_capacity=3;
struct Mp4SceneBootstrapKey{uint64_t epoch=0,job=0;};struct{Mp4SceneBootstrapKey key{};}mp4_scene_source_bootstrap;
bool mp4_scene_bootstrap_key(const Mp4SceneBootstrapKey&key){return key.epoch==hold_model::source&&key.job==hold_model::job;}
struct{bool current()const{return true;}}mp4_early_source_gates;
struct{hold_model::Source source{};}mp4_scene_host;
struct Mp4SrpRenderKey{uint64_t generation=0,tick=0;bool prewarm=false;};
bool mp4_srp_same_key(const Mp4SrpRenderKey&a,const Mp4SrpRenderKey&b){return a.generation==b.generation&&a.tick==b.tick&&a.prewarm==b.prewarm;}
struct Mp4SrpDispatchHost{
 uint64_t epoch=0,job=0,frame_receipt=0,physical_receipt=0;bool have_frame=false,physical_valid=false;
 struct State{hold_model::Source source{};}*state=nullptr;Mp4SrpRenderKey last{},physical_key{};void*physical_context=nullptr;
}hold_srp;
Mp4SrpDispatchHost::State hold_srp_state;std::atomic<Mp4SrpDispatchHost*>mp4_srp_dispatch_published{nullptr};
bool mp4_srp_dispatch_intent(const Mp4SrpDispatchHost&h,Mp4SrpRenderKey&key){key=h.last;return h.have_frame;}
bool mp4_srp_dispatch_draw_receipt(Mp4SrpDispatchHost&h,uint64_t job,uint64_t tick,bool prewarm,Mp4RenderContext context,void*camera,uint64_t draw,uint64_t*frame){
 assert(&h==&hold_srp&&draw&&frame&&context.pointer==hold_model::context&&camera==hold_model::camera);
 if(!mp4_srp_same_key(h.last,{job,tick,prewarm}))return false;
 ++hold_model::draw_receipts;*frame=h.frame_receipt;return true;
}
hold_model::Gpu mp4_gpu_auxiliary_host;
bool(*mp4_gpu_graphics_producers_closed)(uint64_t,uint64_t)=hold_model::graphics_closed;
Mp4RenderCamera mp4_render_stack_original=nullptr,mp4_render_camera_original=nullptr;
void mp4_render_stack_hook(Mp4RenderContext,void*,Method*);
void mp4_render_camera_hook(Mp4RenderContext,void*,Method*);
void mp4_owned_render_call(Mp4RenderCamera,Mp4RenderContext,void*,Method*);
void mp4_particle_render_observed(Mp4RenderCamera,Mp4RenderContext,void*,Method*);
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wmisleading-indentation"
// SHIPPING_HOLD_HOST
#pragma GCC diagnostic pop
// SHIPPING_HOLD_HOOKS
void hold_manual_original(void*,Method*){assert(!"no native Camera.Render belongs to these draws");}
void hold_install(Mp4RenderCamera original){
 mp4_render_stack_original=mp4_render_camera_original=original;mp4_camera_manual_render_original=hold_manual_original;
 const auto address=[](auto p){return reinterpret_cast<void*>(p);};const auto location=[](auto*p){return reinterpret_cast<void**>(p);};
 mp4_managed_hook_receipts[0]={1,reinterpret_cast<void*>(0x501),address(original),location(&mp4_render_stack_original),address(mp4_render_stack_hook)};
 mp4_managed_hook_receipts[1]={2,reinterpret_cast<void*>(0x502),address(original),location(&mp4_render_camera_original),address(mp4_render_camera_hook)};
 mp4_managed_hook_receipts[2]={3,reinterpret_cast<void*>(0x503),address(hold_manual_original),location(&mp4_camera_manual_render_original),address(mp4_camera_manual_render_hook)};
 mp4_managed_hook_count=3;
}
void hold_acquire(){
 const uint64_t source=hold_model::source;const hold_model::Source selected{hold_model::player,hold_model::presenter,hold_model::camera};
 mp4_scene_source_bootstrap.key={source,hold_model::job};mp4_scene_host.source=selected;hold_srp_state.source=selected;
 hold_srp.epoch=source;hold_srp.job=hold_model::job;hold_srp.frame_receipt=hold_model::logical_frame;hold_srp.physical_receipt=hold_model::physical_frame;
 hold_srp.last=hold_srp.physical_key={hold_model::job,hold_model::prewarm?0:hold_model::tick,hold_model::prewarm};
 hold_srp.have_frame=hold_srp.physical_valid=true;hold_srp.state=&hold_srp_state;hold_srp.physical_context=hold_model::context;
 mp4_srp_dispatch_published=&hold_srp;assert(mp4_render_hold_acquire(source,hold_model::job)==Mp4SceneResult::ok);
}
void hold_unwound(){assert(mp4_render_hold_readers_idle()&&!Mp4RenderHoldReader::current&&!Mp4RenderHoldOriginal::current&&!Mp4RenderHoldFrame::current);}
