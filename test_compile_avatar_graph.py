import copy
from types import SimpleNamespace as NS
import unittest

from build_game_skin_plan import make_instance
from compile_avatar_graph import compile_graph,validate_graph,inspect_graph
from decode_game_instances import candidate,DecoderState


def schema():
    definitions=[('Model',[('Name',49),('PrimaryPart',28),('numExpectedDirectChildren',10)]),
        ('MeshPart',[('Name',49),('MeshContent',61),('size',22),('InitialSize',22),('numExpectedDirectChildren',10)]),
        ('Vector3Value',[('Name',49),('Value',22)]),('NumberValue',[('Name',49),('Value',12)]),
        ('Attachment',[('Name',49)]),('AnimationConstraint',[('Name',49),('Attachment0',28),('Attachment1',28)])]
    classes=[];properties=[]
    for index,(name,fields) in enumerate(definitions):
        props=[]
        for key,kind in fields:
            p=NS(name=key,type_id=kind,enum_id=0,instance_name=name,network_id=len(properties));props.append(p);properties.append(p)
        classes.append(NS(name=name,network_id=index,properties=props))
    return NS(instances=classes,properties=properties,content_prefixes=['rbxassetid://'],enums=[])


class AvatarGraphCompilerTests(unittest.TestCase):
    def graph(self):
        return {'scope':'StudioNPCVisualGraph','format_version':1,'instances':[
            {'id':1,'class':'Model','properties':{'Name':'FullAvatar','PrimaryPart':{'reference':2,'external':False}}},
            {'id':2,'parent':1,'class':'MeshPart','properties':{'Name':'Head','MeshId':'rbxassetid://123','Size':[1,2,3]}},
            {'id':3,'parent':2,'class':'Vector3Value','properties':{'Name':'OriginalSize','Value':[.8,1.5,2]}},
            {'id':4,'parent':1,'class':'NumberValue','properties':{'Name':'BodyWidthScale','Value':0.8399999737739563}},
        ],'unreadable':[{'id':2,'class':'MeshPart','property':'InitialSize'}]}

    def test_complete_offline_graph_keeps_mesh_size_reference_and_recorded_double(self):
        graph=self.graph();before=copy.deepcopy(graph)
        result=compile_graph(graph,schema(),first_id=100)
        self.assertEqual(graph,before);self.assertFalse(result['enabled'])
        self.assertEqual(result['execution_scope'],'offline_full_avatar_graph')
        self.assertFalse(result['replaces_existing_player']);self.assertEqual(result['constructor_round_trips_passed'],4)
        payload=bytes.fromhex(result['payloads_hex'][0]);state=DecoderState(schema=schema());offset=1;rows=[]
        while offset<len(payload)-1:
            row=candidate(payload,offset,state);rows.append(row);offset=row['record_end']
        self.assertEqual(len(rows),4)
        head=next(r for r in rows if r['class']=='MeshPart')
        self.assertEqual(next(p['value'] for p in head['properties'] if p['name']=='MeshContent'),{'kind':'uri','uri':'rbxassetid://123'})
        number=next(r for r in rows if r['class']=='NumberValue')
        prop=next(p for p in number['properties'] if p['name']=='Value')
        # Bytes independently observed in the Windows body-width scale record.
        self.assertEqual(prop['encoded_hex'],'000000a047e1ea3f');self.assertEqual(prop['value'],'0.840000')

    def test_missing_fields_and_escaping_references_do_not_produce_partial_candidate(self):
        graph=self.graph();graph['instances'].pop(2)
        with self.assertRaisesRegex(ValueError,'Unresolved'):compile_graph(graph,schema())
        graph=self.graph();graph['instances'][0]['properties']['PrimaryPart']={'reference':99,'external':True}
        with self.assertRaisesRegex(ValueError,'escapes'):compile_graph(graph,schema())

    def test_new_animation_constraints_require_both_bound_attachments(self):
        graph=self.graph();graph['instances']+=[
            {'id':5,'parent':2,'class':'Attachment','properties':{'Name':'NeckRigAttachment'}},
            {'id':6,'parent':2,'class':'Attachment','properties':{'Name':'OtherNeckRigAttachment'}},
            {'id':7,'parent':2,'class':'AnimationConstraint','properties':{'Name':'Neck',
                'Attachment0':{'reference':5,'external':False},'Attachment1':{'reference':6,'external':False}}}]
        result=compile_graph(graph,schema());self.assertEqual(result['class_counts']['AnimationConstraint'],1)
        graph['instances'][-1]['properties'].pop('Attachment1')
        with self.assertRaisesRegex(ValueError,'Unbound'):compile_graph(graph,schema())

    def test_cycles_missing_parents_and_executable_nodes_are_rejected(self):
        for mutate in (
            lambda g:g['instances'][1].update(parent=3),
            lambda g:g['instances'][1].update(parent=99),
            lambda g:g['instances'][1].update({'class':'LocalScript'}),
        ):
            graph=self.graph();mutate(graph)
            with self.assertRaises(ValueError):validate_graph(graph)

    def test_native_double_record_decodes_to_scale_instead_of_zero(self):
        s=schema();value=0.8399999737739563
        wire=make_instance(s,'NumberValue',10,None,{'Value':value})
        parsed=candidate(wire,0,DecoderState(schema=s))
        self.assertEqual(parsed['properties'][0]['value'],'0.840000')

    def test_inspection_reports_missing_fields_and_never_exports_packets(self):
        graph=self.graph();graph['unreadable'].append({'id':2,'class':'MeshPart','property':'PrivateField'})
        with self.assertRaisesRegex(ValueError,'Unresolved visual fields'):compile_graph(graph,schema())
        report=inspect_graph(graph,schema())
        self.assertFalse(report['visual_fields_complete']);self.assertNotIn('payloads_hex',report)
        self.assertEqual(report['unresolved_fields'],[{'id':2,'class':'MeshPart','property':'PrivateField'}])
        self.assertEqual(report['constructor_round_trips_passed'],4)

    def test_description_colors_require_exact_matching_body_part_children(self):
        s=schema();fields=[('Name',49),('HeadColor',19)]
        def add(name,properties):
            props=[]
            for key,kind in properties:
                p=NS(name=key,type_id=kind,enum_id=0,instance_name=name,network_id=len(s.properties));s.properties.append(p);props.append(p)
            s.instances.append(NS(name=name,network_id=len(s.instances),properties=props))
        add('HumanoidDescription',[('Name',49)])
        add('BodyPartDescription',[('Name',49),('BodyPart',7),('Color',19)])
        graph=self.graph();color=[1,.5,0]
        graph['instances'] += [
            {'id':5,'parent':1,'class':'HumanoidDescription','properties':{'Name':'Description','HeadColor':color}},
            {'id':6,'parent':5,'class':'BodyPartDescription','properties':{'Name':'Head','BodyPart':0,'Color':color}}]
        report=compile_graph(graph,s)
        self.assertEqual(report['omitted_fields'][0]['property'],'HeadColor')
        graph['instances'][-1]['properties']['Color']=[0,0,0]
        with self.assertRaisesRegex(ValueError,'no matching replicated'):compile_graph(graph,s)


if __name__=='__main__':unittest.main()
